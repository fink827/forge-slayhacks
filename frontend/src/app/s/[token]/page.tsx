import ShareView from "@/components/Share";

// The desktop app's static build (FORGE_DESKTOP=1) needs one known page for this route; the backend
// serves that page for every /s/<token>, and ShareView then reads the real token from the address.
// On the website, other tokens still render on demand (dynamicParams stays true).
export function generateStaticParams() {
  return [{ token: "_" }];
}

export default async function Page({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return <ShareView token={token} />;
}
