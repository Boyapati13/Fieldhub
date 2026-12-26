import { DashboardClient } from "@/components/DashboardClient";
import { getOverview } from "@/lib/fieldhub";

export const dynamic = "force-dynamic";

export default async function HomePage() {
  const initial = await getOverview();
  return <DashboardClient initial={initial} />;
}
