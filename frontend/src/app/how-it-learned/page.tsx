import type { Metadata } from "next";
import HowItLearned from "@/components/learned/HowItLearned";
import { preview } from "@/lib/preview";

const description = "A small open model, a set of requests for machines, and a teacher that builds every answer in CAD and measures it. Step through real examples in 3D.";

export const metadata: Metadata = preview("FORGE: how the small model learns to design machines", description,
  "/og/how-it-learned.jpg", "FORGE: machines its small model designed, in 3D.");

export default function Page() {
  return <HowItLearned />;
}
