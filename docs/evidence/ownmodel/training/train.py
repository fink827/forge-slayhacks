"""Fine-tune a small open model on FORGE's verified pairs. Each JSONL line: {"messages": [{"role", "content"}, ...]}.
Loss is taken on the assistant's turns only. LoRA by default; --full trains every weight of the language model.
  python train.py --model models/Qwen3.5-0.8B --data train.jsonl --dev dev.jsonl --out runs/a --minutes 60"""
import argparse, json, math, random, time
from pathlib import Path
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, get_cosine_schedule_with_warmup

def args():
    a = argparse.ArgumentParser()
    a.add_argument("--model", required=True); a.add_argument("--data", required=True); a.add_argument("--dev", required=True)
    a.add_argument("--out", required=True); a.add_argument("--epochs", type=float, default=3); a.add_argument("--minutes", type=float, default=0)
    a.add_argument("--lr", type=float, default=2e-4); a.add_argument("--batch", type=int, default=16, help="rows per step"); a.add_argument("--tokens", type=int, default=2400, help="padded tokens on the card at once"); a.add_argument("--longest-first", action="store_true", help="memory trial")
    a.add_argument("--rank", type=int, default=32); a.add_argument("--full", action="store_true"); a.add_argument("--max-len", type=int, default=1024)
    a.add_argument("--seed", type=int, default=0); a.add_argument("--limit", type=int, default=0)
    return a.parse_args()

def ids(tok, messages, gen=False):
    out = tok.apply_chat_template(messages, tokenize=True, add_generation_prompt=gen, enable_thinking=False, return_dict=False)
    return list(out[0]) if out and isinstance(out[0], (list, tuple)) else list(out)

def encode(tok, messages, max_len):
    """Token ids, and labels that are -100 everywhere but on assistant turns."""
    x, y = [], []
    for i, m in enumerate(messages):
        if m["role"] != "assistant":
            continue
        before = ids(tok, messages[:i], gen=True)
        answer = tok(m["content"], add_special_tokens=False)["input_ids"] + [tok.convert_tokens_to_ids("<|im_end|>")]
        if i == len(messages) - 1:            # the prompt is encoded as at run time, so training and use match exactly
            x, y = before + answer, [-100] * len(before) + answer
    return (x, y) if x and len(x) <= max_len else None

def load(path, tok, max_len, limit=0):
    rows = [json.loads(l) for l in open(path) if l.strip()]
    enc = [encode(tok, r["messages"], max_len) for r in (rows[:limit] if limit else rows)]
    kept = [e for e in enc if e]
    print(f"{path}: {len(kept)} used, {len(enc) - len(kept)} too long or without an answer", flush=True)
    return kept

def pack(order, rows, tokens, most):
    """Groups of rows of similar length whose padded size stays under `tokens`: what is on the card at once never depends on luck."""
    out = []
    for i in sorted(order, key=lambda j: len(rows[j][0])):
        if out and len(out[-1]) < most and (len(out[-1]) + 1) * len(rows[i][0]) <= tokens: out[-1].append(i)
        else: out.append([i])
    return out

def collate(rows, pad):
    n = -(-max(len(x) for x, _ in rows) // 64) * 64             # few different sizes, so memory blocks are used again
    X = torch.full((len(rows), n), pad); Y = torch.full((len(rows), n), -100); M = torch.zeros(len(rows), n, dtype=torch.long)
    for i, (x, y) in enumerate(rows):
        X[i, :len(x)] = torch.tensor(x); Y[i, :len(y)] = torch.tensor(y); M[i, :len(x)] = 1
    return dict(input_ids=X.cuda(), labels=Y.cuda(), attention_mask=M.cuda())

def answer_loss(model, b):
    """Scores over the vocabulary are worked out only where an answer token is predicted: a whole batch of them does not fit in
    the card. Returns (loss, answer tokens, rows that are right at every token)."""
    inner = model.get_base_model() if hasattr(model, "get_base_model") else model
    h = inner.model(input_ids=b["input_ids"], attention_mask=b["attention_mask"]).last_hidden_state[:, :-1]
    y = b["labels"][:, 1:]; at = y != -100
    logits = inner.lm_head(h[at]).float(); want = y[at]
    wrong = torch.zeros(len(y), device=y.device).index_add_(0, at.nonzero()[:, 0], (logits.argmax(-1) != want).float())
    return torch.nn.functional.cross_entropy(logits, want), int(at.sum()), int((wrong == 0).sum())

def main():
    torch.cuda.set_per_process_memory_fraction(0.88)       # past the card's own memory Windows lends slow system memory without a word
    a = args(); random.seed(a.seed); torch.manual_seed(a.seed); out = Path(a.out).expanduser(); out.mkdir(parents=True, exist_ok=True)
    tok = AutoTokenizer.from_pretrained(Path(a.model).expanduser())
    model = AutoModelForCausalLM.from_pretrained(Path(a.model).expanduser(), dtype=torch.bfloat16).cuda()
    model.config.use_cache = False; model.gradient_checkpointing_enable(); model.enable_input_require_grads()
    if not a.full:
        from peft import LoraConfig, get_peft_model
        model = get_peft_model(model, LoraConfig(r=a.rank, lora_alpha=a.rank * 2, lora_dropout=0.05, target_modules="all-linear", task_type="CAUSAL_LM"))
        model.print_trainable_parameters()
    pad = tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id
    train, dev = load(a.data, tok, a.max_len, a.limit), load(a.dev, tok, a.max_len, 400)
    params = [p for p in model.parameters() if p.requires_grad]
    for p in params: p.data = p.data.float()                        # the trained weights are kept in 32 bit
    opt = torch.optim.AdamW(params, lr=a.lr, weight_decay=0.01, fused=True)
    total = max(1, math.ceil(len(train) / a.batch * a.epochs)); sched = get_cosine_schedule_with_warmup(opt, min(100, total // 10), total)

    def evaluate():
        model.eval(); s = n = right = 0
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            for g in pack(range(len(dev)), dev, a.tokens, a.batch):
                l, k, ok = answer_loss(model, collate([dev[j] for j in g], pad)); s += float(l) * k; n += k; right += ok
        model.train(); return s / max(n, 1), right / max(len(dev), 1)

    def save(name):
        d = out / name; (model if a.full else model.merge_and_unload()).save_pretrained(d); tok.save_pretrained(d); print("saved", d, flush=True)

    t0 = time.time(); step = micro = 0; log = open(out / "log.jsonl", "a"); stop = False; model.train()
    while step < total and not stop:
        order = list(range(len(train))); random.shuffle(order)
        batches = [g for i in range(0, len(order), 800) for g in pack(order[i:i + 800], train, a.tokens, a.batch)]; random.shuffle(batches)
        if a.longest_first: batches.sort(key=lambda b: -max(len(train[j][0]) for j in b))
        for b in batches:
            with torch.autocast("cuda", torch.bfloat16): loss = answer_loss(model, collate([train[j] for j in b], pad))[0]
            if not torch.isfinite(loss): raise SystemExit(f"loss is {loss} at step {step}: stopped, nothing saved over")
            (loss * len(b) / a.batch).backward(); micro += len(b)
            if micro < a.batch: continue
            micro = 0
            torch.nn.utils.clip_grad_norm_(params, 1.0); opt.step(); sched.step(); opt.zero_grad(set_to_none=True); step += 1
            if step % 20 == 0:
                r = dict(step=step, of=total, loss=round(loss.item(), 4), min=round((time.time() - t0) / 60, 1), gb=round(torch.cuda.max_memory_allocated() / 2**30, 1), held=round(torch.cuda.memory_reserved() / 2**30, 1))
                if step % 200 == 0: r["dev_loss"], r["dev_exact"] = (round(v, 4) for v in evaluate()); model.save_pretrained(out / "checkpoint")
                print(r, flush=True); log.write(json.dumps(r) + "\n"); log.flush()
            stop = step >= total or bool(a.minutes and time.time() - t0 > a.minutes * 60)
            if stop: break
    r = dict(final=True, step=step, min=round((time.time() - t0) / 60, 1)); r["dev_loss"], r["dev_exact"] = (round(v, 4) for v in evaluate())
    print(r, flush=True); log.write(json.dumps(r) + "\n"); save("model")

if __name__ == "__main__": main()
