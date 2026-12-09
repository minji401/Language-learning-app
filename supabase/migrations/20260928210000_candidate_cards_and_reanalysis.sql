alter table public.profiles
  add column if not exists include_self_utterances boolean not null default false;

alter table public.recordings
  add column if not exists duration_ms integer,
  add column if not exists reanalysis_count integer not null default 0;

alter table public.recordings
  drop constraint if exists recordings_duration_ms_check;

alter table public.recordings
  add constraint recordings_duration_ms_check
  check (duration_ms is null or duration_ms >= 0);

alter table public.sentences
  alter column saved set default false;

alter table public.sentences
  add column if not exists speaker_role text;

alter table public.sentences
  drop constraint if exists sentences_speaker_check;

alter table public.sentences
  add constraint sentences_speaker_check
  check (speaker is null or speaker ~ '^[A-Z]$');

alter table public.sentences
  drop constraint if exists sentences_speaker_role_check;

alter table public.sentences
  add constraint sentences_speaker_role_check
  check (speaker_role is null or speaker_role in ('self', 'other'));

update public.sentences
set speaker_role = case
  when speaker is null or speaker = 'A' then 'self'
  else 'other'
end
where speaker_role is null;
