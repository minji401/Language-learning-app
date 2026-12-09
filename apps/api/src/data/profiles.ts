import { HttpError } from "../http";
import { getSupabaseAdmin } from "../lib/supabase";

export async function getIncludeSelfUtterances(userId: string) {
  const { data, error } = await getSupabaseAdmin()
    .from("profiles")
    .select("include_self_utterances")
    .eq("id", userId)
    .maybeSingle();

  if (error) throw new HttpError(500, error.message);
  return Boolean(data?.include_self_utterances);
}
