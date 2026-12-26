import { NextResponse } from "next/server";
import { getOverview } from "@/lib/fieldhub";

export const dynamic = "force-dynamic";

export async function GET() {
  const payload = await getOverview();
  return NextResponse.json(payload);
}
