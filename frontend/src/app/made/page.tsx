import type { Metadata } from "next";
import Made from "@/components/made/Made";
import { preview } from "@/lib/preview";

const title = "FORGE: machines our own AI designed";
const description = "Each began as one sentence. FORGE's own small AI model wrote the machine; FORGE's code built it in CAD, checked it and measured it. The answers are recorded: the model itself is not released. Open any machine and run it.";

export const metadata: Metadata = preview(title, description, "/og/made.jpg", "FORGE: six of the machines its own AI designed, in 3D.");

export default function Page() {
  return <Made />;
}
