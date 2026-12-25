#!/usr/bin/env bash
# Read-only lookups in Raven's database. Usage: q.sh <videos|ready|coverage|speakers|exchanges|chunks|sql> [arg] [arg]
set -euo pipefail
psql() { docker exec -i raven-db psql -U raven -d raven -P pager=off -v ON_ERROR_STOP=1 "$@"; }
like() { printf "%%%s%%" "${1:-}"; }

case "${1:-}" in
  videos)
    psql -v ch="$(like "${2:-}")" <<'SQL'
select c.name as channel, v.youtube_video_id as id, v.transcript_status as transcript,
       round(v.duration_seconds / 60.0) as min, left(v.title, 60) as title
from videos v join channels c on c.id = v.channel_id
where c.name ilike :'ch' order by c.name, v.published_at desc;
SQL
    ;;
  ready)
    psql -v ch="$(like "${2:-}")" <<'SQL'
select c.name as channel, v.youtube_video_id as id, round(v.duration_seconds / 60.0) as min,
       (d.id is not null) as diarized, left(v.title, 60) as title
from videos v join channels c on c.id = v.channel_id
left join diarizations d on d.video_id = v.id
where c.name ilike :'ch' and v.transcript_status = 'fetched'
order by c.name, v.published_at desc;
SQL
    ;;
  coverage)
    psql <<'SQL'
select c.name as channel, count(*) as videos,
       count(*) filter (where v.transcript_status = 'fetched') as transcripts,
       count(*) filter (where v.chapters_source = 'description') as ch_description,
       count(*) filter (where v.chapters_source = 'youtube') as ch_youtube,
       count(*) filter (where v.chapters_source = 'none') as ch_none,
       count(d.id) as diarized
from videos v join channels c on c.id = v.channel_id
left join diarizations d on d.video_id = v.id
group by c.name order by c.name;
SQL
    ;;
  speakers)
    psql -v vid="${2:-%}" <<'SQL'
select v.youtube_video_id as id, s.label, round((s.speaking_seconds / 60.0)::numeric, 1) as minutes,
       p.name as person, s.attribution, s.method, s.confidence
from video_speakers s join videos v on v.id = s.video_id
left join people p on p.id = s.person_id
where v.youtube_video_id like :'vid'
order by v.youtube_video_id, s.speaking_seconds desc;
SQL
    ;;
  exchanges)
    psql -v vid="${2:?video id}" <<'SQL'
select round(e.question_start::numeric, 1) as q_start, round(e.question_end::numeric, 1) as q_end,
       round(e.start_seconds::numeric, 1) as start, round(e.end_seconds::numeric, 1) as "end",
       e.asker, e.answerers, e.kind
from exchanges e join videos v on v.id = e.video_id
where v.youtube_video_id = :'vid' order by e.start_seconds;
SQL
    ;;
  chunks)
    psql -v vid="${2:?video id}" -v chunker="${3:-pause_v1}" <<'SQL'
select k.chunk_index as i, round(k.start_seconds::numeric, 1) as start,
       round(k.end_seconds::numeric, 1) as "end", k.topics, k.speakers,
       k.context is not null as ctx, left(k.text, 70) as text
from transcript_chunks k join videos v on v.id = k.video_id
where v.youtube_video_id = :'vid' and k.chunker = :'chunker' order by k.chunk_index;
SQL
    ;;
  sql)
    psql -c "${2:?sql text}"
    ;;
  *)
    echo "usage: q.sh videos|ready [channel] | coverage | speakers [video_id] | exchanges VIDEO_ID | chunks VIDEO_ID [chunker] | sql \"...\"" >&2
    exit 1
    ;;
esac
