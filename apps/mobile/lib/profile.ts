import { currentSession, requireSession } from "@/lib/session";
import { getSupabase } from "@/lib/supabase";

export async function getIncludeSelfUtterances() {
  const session = await currentSession();
  if (!session) return false;

  const { data, error } = await getSupabase()
    .from("profiles")
    .select("include_self_utterances")
    .eq("id", session.user.id)
    .maybeSingle();

  if (error) throw new Error(error.message);
  return Boolean(data?.include_self_utterances);
}

export async function setIncludeSelfUtterances(includeSelfUtterances: boolean) {
  const session = await requireSession();
  const { error } = await getSupabase()
    .from("profiles")
    .update({ include_self_utterances: includeSelfUtterances })
    .eq("id", session.user.id);

  if (error) throw new Error(error.message);
}
