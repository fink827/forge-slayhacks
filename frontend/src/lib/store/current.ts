// Which design is on screen, while answers arrive in any order: the sidebar stays usable during a
// request, so an answer can belong to a project the user has left, or be older than one already shown.
import { ApiError, api } from "../api";
import type { Project } from "../types";
import type { ForgeState } from "./index";
import { errOf } from "./util";

type Set = (p: Partial<ForgeState>) => void;
type Get = () => ForgeState;

let opens = 0;
/** Start replacing the design on screen (open, new, template, copy). The answer counts only while
 *  the returned check is true: the user has not gone somewhere else since. */
export function startOpen() {
  const mine = ++opens;
  return () => mine === opens;
}

let owner = 0;
/** The busy line of one request. A request that ends does not clear the line of a newer one. */
export function startBusy(set: Set, busy: NonNullable<ForgeState["busy"]>) {
  const mine = ++owner;
  const put = (b: ForgeState["busy"]) => { if (mine === owner) set({ busy: b }); };
  put(busy);
  return { label: put, done: () => put(null) };
}
/** The user left what the busy line was about. */
export function dropBusy(set: Set) {
  owner++;
  set({ busy: null });
}

export const onScreen = (get: Get, projectId: string) => get().project?.id === projectId;

/** Show an answer about a project together with its geometry (`rest`), if that project is still the one
 *  open. An answer older than what is shown only adds its messages. False: it was not shown. */
export function show(set: Set, get: Get, project: Project, rest: Partial<ForgeState> = {}): boolean {
  const now = get().project;
  if (now?.id !== project.id) return false;
  if (project.updated_at < now.updated_at) { addMessages(set, get, project); return false; }
  // "Gear" hidden in a gear pair is not the one gear that replaces the pair: another part type starts with all of it shown
  const other = !!rest.build && rest.build.spec.template !== get().build?.spec.template;
  set({ project, ...rest, ...(other ? { hidden: {} } : {}) });
  return true;
}

/** A note was added to a project's conversation: take the messages, leave its versions alone. */
export function addMessages(set: Set, get: Get, project: Project) {
  const now = get().project;
  if (now?.id === project.id && project.messages.length >= now.messages.length) set({ project: { ...now, messages: project.messages } });
}

/** After a lost answer: what the server holds for this project, with the geometry that goes with it. */
export async function reload(set: Set, get: Get, projectId: string) {
  const project = await api.project(projectId);
  const same = project.head_version_id === get().project?.head_version_id;
  const build = same || !project.head_version_id ? undefined : (await api.projectBuild(projectId, project.head_version_id)).build;
  show(set, get, project, build ? { build, selection: null, measure: [] } : {});
}

/** An error, with the project's name when it is about one that is no longer on screen. */
export function errorFor(get: Get, project: Project, e: unknown): ForgeState["error"] {
  const err = errOf(e);
  return onScreen(get, project.id) ? err : { message: `${project.name}: ${err.message}`, errors: [] };
}

/** The server answered that this version cannot be built (or not in time), as against no answer. */
export const cannotBuild = (e: unknown) => e instanceof ApiError && (e.status === 422 || e.status === 504);
