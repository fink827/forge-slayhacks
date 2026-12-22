import type { Metadata } from "next";
import Workspace from "@/components/Workspace";

export const metadata: Metadata = { title: "FORGE: make one part" };

export default function Page() {
  return <Workspace />;
}
