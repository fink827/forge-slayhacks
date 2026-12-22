import type { Metadata } from "next";
import SystemsWorkspace from "@/components/systems/SystemsWorkspace";
import { forAddress, MACHINE } from "@/lib/preview";

type Query = { searchParams: Promise<Record<string, string | string[] | undefined>> };

// The preview of a pasted link depends on which machine the address names. The desktop app's pages are plain files and have none.
export async function generateMetadata({ searchParams }: Query): Promise<Metadata> {
  if (process.env.FORGE_DESKTOP === "1") return MACHINE;
  return (await forAddress(await searchParams)) ?? MACHINE;
}

export default function Page() {
  return <SystemsWorkspace />;
}
