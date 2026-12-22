import type { Metadata } from "next";
import TablePage from "@/components/systems/TablePage";
import { forAddress } from "@/lib/preview";

type Query = { searchParams: Promise<Record<string, string | string[] | undefined>> };
const TITLE = "A machine on your table · FORGE";

export async function generateMetadata({ searchParams }: Query): Promise<Metadata> {
  const found = process.env.FORGE_DESKTOP === "1" ? null : await forAddress(await searchParams);
  return found ? { ...found, title: TITLE } : { title: TITLE };
}

export default function Page() {
  return <TablePage />;
}
