"""Persistent game history -> personalised coaching.

Each analysed game is turned into one compact JSON record (`build_game_record`) and appended
to `<DATA_DIR>/history/games.jsonl` (`record_game`). Records carry both the raw provenance
(`platform`, `player_name`) and a resolved canonical `player_id`, so one person's several
lichess/chess.com accounts fold into a single coaching profile via `<DATA_DIR>/identities.json`.

The JSONL is append-only; readers dedupe by keeping the latest record per
`(game_id, reviewed_side)` (`load_records`). From those records we aggregate a small,
prompt-ready `profile` (`build_profile`) cached at `<DATA_DIR>/profiles/<player_id>.json`.

Everything here is engine-free and deterministic. Who the user is lives in `identity`, the themes
behind a mistake in `motifs`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Optional

from server import config
from server.core import game_info, identity, multipgn, openings
from server.core import session as session_mod
from server.core.evaluation import SCORING_VERSION, classify_speed
from server.core.motifs import LABELS, game_phase, tag_motifs, time_control_base, time_motifs
from server.core.session import ReviewSession

SCHEMA_VERSION = 1
_write_lock = threading.RLock()


# --------------------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------------------
def _data_dir(data_dir: Optional[str]) -> str:
    return data_dir if data_dir is not None else config.DATA_DIR


def _history_path(data_dir: Optional[str] = None) -> str:
    return os.path.join(_data_dir(data_dir), "history", "games.jsonl")


def _profile_path(player_id: str, data_dir: Optional[str] = None) -> str:
    return os.path.join(_data_dir(data_dir), "profiles", f"{_safe(player_id)}.json")


def _safe(name: str) -> str:
    """Filesystem-safe slug for a player_id."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name or "unknown").strip("_") or "unknown"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _view_summary(agg: dict) -> str:
    """One-line summary of an aggregate view (accuracy, top motifs, weakest phase)."""
    bits = []
    if agg.get("avg_accuracy") is not None:
        r = agg.get("results", {})
        bits.append(
            f"accuracy {agg['avg_accuracy']}% "
            f"({r.get('win', 0)}W-{r.get('loss', 0)}L-{r.get('draw', 0)}D)"
        )
    motifs = agg.get("top_motifs", [])
    if motifs:
        named = ", ".join(
            f"{LABELS.get(m['motif'], m['motif'])} (×{m['count']})" for m in motifs[:4]
        )
        bits.append(f"recurring: {named}")
    if agg.get("weakest_phase"):
        bits.append(f"weakest phase {agg['weakest_phase']}")
    return "; ".join(bits)


def format_profile_for_prompt(profile: dict) -> Optional[str]:
    """Render the hybrid profile as a compact coaching block for the chat prompt (None if empty)."""
    recent = profile.get("recent") or {}
    if not recent.get("games"):
        return None
    out = [
        "The user's play profile — use it to personalise advice and point out recurring patterns "
        "when relevant (don't force it if it doesn't apply):"
    ]
    window = recent.get("window")
    scope = f"last {window} games" if window else f"all {recent['games']} games"
    out.append(f"- Recent form ({scope}): {_view_summary(recent)}.")

    # Per-mode breakdown — only worth stating when the player has played more than one mode,
    # so coaching can weigh the CURRENT game's mode and note where patterns diverge by speed.
    by_speed = [s for s in recent.get("by_speed", []) if s.get("speed") != "unknown"]
    if len(by_speed) >= 2:
        parts = []
        for s in by_speed:
            acc = f"{s['avg_accuracy']}% acc" if s.get("avg_accuracy") is not None else "acc n/a"
            parts.append(f"{s['speed']} ×{s['games']} ({acc}, {s['blunders_per_game']} blunders/game)")
        out.append(
            "- By mode: " + "; ".join(parts) + ". Mistake tolerance differs by mode — judge the "
            "current game against its own mode (faster time controls warrant more lenient "
            "expectations)."
        )

    lifetime = profile.get("lifetime") or {}
    # Only show lifetime if it covers a different (larger) set than the recent window.
    if lifetime.get("games") and lifetime["games"] != recent["games"]:
        out.append(f"- Lifetime ({lifetime['games']} games): {_view_summary(lifetime)}.")
        ra, la = recent.get("avg_accuracy"), lifetime.get("avg_accuracy")
        if ra is not None and la is not None and abs(ra - la) >= 2:
            trend = "improving" if ra > la else "slipping"
            out.append(
                f"- Trend: {trend} — recent accuracy {ra}% vs lifetime {la}%. "
                "Weight the recent form more heavily."
            )
    return "\n".join(out)


def is_recurring(motif: str, data_dir: Optional[str]) -> bool:
    """True if `motif` is a repeated theme in the player's recent profile (best-effort)."""
    try:
        profile = get_my_profile(data_dir)
        for entry in (profile.get("recent") or {}).get("top_motifs", []):
            if entry.get("motif") == motif and entry.get("count", 0) >= 2:
                return True
    except Exception:
        return False
    return False


# --------------------------------------------------------------------------------------
# Record building
# --------------------------------------------------------------------------------------
def _int_or_none(raw: str) -> Optional[int]:
    raw = (raw or "").strip()
    return int(raw) if raw.isdigit() else None


def _played_key(record: dict) -> tuple[str, str]:
    # Older installs saved the date only. Read the tags without replaying the game.
    played = record.get("played_at")
    if not played and record.get("pgn"):
        played = game_info.played_at(multipgn.headers_of(record["pgn"]))
    return played or record.get("date") or "", record.get("analyzed_at") or ""


def _full_move_ucis(sess: ReviewSession) -> list[str]:
    ucis = [n["move_uci"] for n in sess.timeline if n.get("move_uci")]
    if ucis:
        return ucis
    return [m.move_uci for m in sess.all_moves]  # fallback (reviewed side only)


def _game_id(sess: ReviewSession) -> str:
    blob = "".join(_full_move_ucis(sess))
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]


def build_game_record(sess: ReviewSession, data_dir: Optional[str] = None) -> dict:
    """Turn a ReviewSession into one JSONL-ready coaching record."""
    headers = sess.headers
    side = sess.player
    player_id, platform, player_name = identity.resolve_identity(headers, side, data_dir)

    base = time_control_base(headers.get("TimeControl", ""))
    counts: Counter = Counter()
    phase_loss = {"opening": 0.0, "middlegame": 0.0, "endgame": 0.0}
    mistakes = []
    for m in sess.mistakes:
        best_uci = m.best_line_uci[0] if m.best_line_uci else None
        phase = game_phase(m.fen_before, m.move_number)
        counts[m.classification] += 1
        phase_loss[phase] = phase_loss.get(phase, 0.0) + m.win_swing
        motifs = tag_motifs(m.fen_before, m.move_uci, best_uci, m.win_swing, m.eval_before)
        motifs += time_motifs(m.clock_after, m.opp_clock, base)
        mistakes.append(
            {
                "ply": m.ply,
                "move_number": m.move_number,
                "color": m.color,
                "san": m.move_san,
                "uci": m.move_uci,
                "best_san": m.best_move_san,
                "best_uci": best_uci,
                "classification": m.classification,
                "win_before": round(m.win_before, 1),
                "win_after": round(m.win_after, 1),
                "win_drop": round(m.win_swing, 1),
                "phase": phase,
                "fen_before": m.fen_before,
                "clock_after": m.clock_after,
                "opp_clock": m.opp_clock,
                "motifs": motifs,
            }
        )

    plies = max(len(sess.timeline) - 1, 0) or len(sess.all_moves)
    accuracy = sess.accuracy_white if side == "white" else sess.accuracy_black

    # Opening/ECO: trust the PGN headers (Lichess ships them) but fall back to a local lookup
    # when absent (Chess.com bulk exports often omit them) so those games still get named.
    # Engine-free; reuses the timeline FENs we already have.
    eco = headers.get("ECO") or None
    opening = headers.get("Opening") or None
    if not opening:
        fens = [n.get("fen") for n in sess.timeline if n.get("fen")]
        eco2, name2 = openings.classify_from_fens(fens)
        eco = eco or eco2
        opening = name2

    return {
        "schema_version": SCHEMA_VERSION,
        "game_id": _game_id(sess),
        "reviewed_side": side,
        "analyzed_at": _now_iso(),
        "player_id": player_id,
        "platform": platform,
        "player_name": player_name,
        "date": game_info.clean_date(headers),
        "played_at": game_info.played_at(headers),
        "performance": sess.performance.get(side),
        "scoring_version": SCORING_VERSION,
        "library_key": game_info.key(sess.pgn),
        "white": headers.get("White", "?"),
        "black": headers.get("Black", "?"),
        "result": sess.result,
        "player_result": game_info.player_result(sess.result, side),
        "eco": eco,
        "opening": opening,
        "time_control": headers.get("TimeControl") or None,
        "speed": classify_speed(headers.get("TimeControl"), headers.get("Event")),
        "player_elo": _int_or_none(headers.get("WhiteElo" if side == "white" else "BlackElo", "")),
        "opponent_elo": _int_or_none(headers.get("BlackElo" if side == "white" else "WhiteElo", "")),
        "game_url": game_info.game_url_from_headers(headers),
        # Raw PGN so the web board can REOPEN a past game (re-analyse on click). Small
        # (~1-3 KB); records written before this field simply lack it (rows mark has_pgn=False).
        "pgn": sess.pgn,
        "sweep_depth": sess.sweep_depth,
        "review_elo": sess.review_elo,
        "thresholds": sess.thresholds,
        "ply_count": plies,
        "accuracy": round(accuracy, 1),
        "counts": {k: counts.get(k, 0) for k in ("inaccuracy", "mistake", "blunder")},
        "phase_loss": {k: round(v, 1) for k, v in phase_loss.items()},
        "mistakes": mistakes,
    }


# --------------------------------------------------------------------------------------
# Storage (append-only JSONL; readers dedupe)
# --------------------------------------------------------------------------------------
def append_record(record: dict, data_dir: Optional[str] = None) -> None:
    path = _history_path(data_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def load_records(
    player_id: Optional[str] = None, data_dir: Optional[str] = None
) -> list[dict]:
    """All games, deduped to the latest record per (game_id, reviewed_side).

    Optionally filtered to one `player_id`. Bad/blank lines are skipped, not fatal.
    """
    path = _history_path(data_dir)
    latest: dict[tuple, dict] = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(rec, dict):
                    continue
                # Short games often share a move sequence. Keep distinct games
                # apart while retaining legacy IDs used by the puzzle scheduler.
                game = rec.get("library_key") or game_info.link_key(rec.get("game_url"))
                if not game and rec.get("pgn"):
                    game = game_info.key(rec["pgn"])
                key = (game or rec.get("game_id"), rec.get("reviewed_side"))
                prev = latest.get(key)
                if prev is None or rec.get("analyzed_at", "") >= prev.get("analyzed_at", ""):
                    latest[key] = rec
    except FileNotFoundError:
        return []
    records = list(latest.values())
    if player_id is not None:
        pid_lc = player_id.strip().lower()
        records = [r for r in records if str(r.get("player_id") or "").strip().lower() == pid_lc]
    return records


def has_record(sess: ReviewSession, data_dir: Optional[str] = None) -> bool:
    """Is this game+side already in history, with a current score? (A cached analysis can outlive
    its history line, and an upgraded one needs its new score recorded.)"""
    game = game_info.key(sess.pgn)
    return any(r.get("reviewed_side") == sess.player and _current_score(r) and (
        game_info.key(r["pgn"]) == game if r.get("pgn") else r.get("game_id") == _game_id(sess)
    ) for r in load_records(data_dir=data_dir))


def _current_score(record: dict) -> bool:
    return record.get("scoring_version") == SCORING_VERSION


def list_players(data_dir: Optional[str] = None) -> list[str]:
    return sorted({r.get("player_id") for r in load_records(data_dir=data_dir) if r.get("player_id")})


def my_records(data_dir: Optional[str] = None) -> list[dict]:
    """The user's games: those resolving to "me", or the whole history if no handle is configured.

    Without any configured handle nothing can be recognised as the user's, and a single-user
    install only holds games the user chose to review, so everything counts (issue #14).
    """
    records = load_records(data_dir=data_dir)
    if not identity.identity_configured(data_dir):
        return records
    record_is_me = identity.me_matcher(data_dir)[1]
    return [r for r in records if record_is_me(r)]


def history_rows(player_id: Optional[str] = None, data_dir: Optional[str] = None) -> list[dict]:
    """Compact, newest-first list of analysed games for the web history panel.

    Filtered to `player_id` when given (the panel passes `my_player_id()` for "just my games").
    Each row reuses fields already on the record — no recompute — plus `has_pgn` so the frontend
    knows whether the game can be reopened (records written before PGNs were stored can't be).
    """
    records = sorted(
        load_records(player_id=player_id, data_dir=data_dir),
        key=_played_key,
        reverse=True,
    )
    # "Is this me?" is computed at READ time against the CURRENT identity config, not from the
    # record's frozen player_id — so a game keyed by a raw handle (e.g. a chess.com game recorded
    # before that handle was folded into "me") still tints once the handle is added in Settings.
    record_is_me = identity.me_matcher(data_dir)[1]
    rows = []
    for r in records:
        pgn = r.get("pgn")
        rows.append(
            {
                "game_id": r.get("game_id"),
                "player_id": r.get("player_id"),  # lets the panel tint games that are "you"
                "is_me": record_is_me(r),
                "reviewed_side": r.get("reviewed_side"),
                "white": r.get("white"),
                "black": r.get("black"),
                "player_result": r.get("player_result"),
                "accuracy": r.get("accuracy"),
                "sweep_depth": r.get("sweep_depth"),
                "speed": r.get("speed") or "unknown",
                "opening": r.get("opening") or r.get("eco"),
                "date": r.get("date"),
                "played_at": _played_key(r)[0],
                "ply_count": r.get("ply_count"),
                "time_control": r.get("time_control"),
                "opponent_elo": r.get("opponent_elo"),
                "library_key": r.get("library_key"),
                "counts": r.get("counts") or {},
                "game_url": r.get("game_url"),
                "has_pgn": bool(pgn),
                "pgn": pgn,
            }
        )
    return rows


# --------------------------------------------------------------------------------------
# Insights (time-windowed aggregate for the board's Insights panel)
# --------------------------------------------------------------------------------------
def _record_day(r: dict) -> str:
    """The day a game belongs to, as YYYY-MM-DD: when it was PLAYED (the PGN date) if known,
    else when it was analysed. Lexicographic compare works for cutoffs."""
    d = (r.get("date") or "").strip()
    return d if d else (r.get("analyzed_at") or "")[:10]


def insights(days: Optional[int] = None, data_dir: Optional[str] = None) -> dict:
    """Aggregate stats + recurring themes for the configured user's games in a time window.

    `days` limits to games from the last N days (by played date, falling back to analysed
    date); None/0 = all history. Reuses `_aggregate`, plus human labels on the motifs so the
    frontend can render them directly.
    """
    me = identity.my_player_id(data_dir)
    # With an identity configured, insights are about "you". Without one (e.g. a paste-only user
    # who never set a username), aggregate everything — same philosophy as the "My games" list.
    records = my_records(data_dir)
    if days and days > 0:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
        records = [r for r in records if _record_day(r) >= cutoff]

    agg = _aggregate(records)
    for m in agg.get("top_motifs", []):
        m["label"] = LABELS.get(m["motif"], m["motif"])
    return {"player_id": me, "days": days or 0, **agg}


# --------------------------------------------------------------------------------------
# Derived profile (rebuildable cache)
# --------------------------------------------------------------------------------------
def _accuracy(record: dict, current_only: bool) -> Optional[float]:
    return record.get("accuracy") if not current_only or _current_score(record) else None


def _aggregate(records: list[dict], current_only: Optional[bool] = None) -> dict:
    """Aggregate a list of game records into one stats view (accuracy, motifs, phases, openings).

    Accuracy scores from before and after the scoring change can't be averaged together. Once any
    game has a current score only those count (`current_only`); everything else uses every game.
    """
    if current_only is None:
        current_only = any(_current_score(r) for r in records)
    agg: dict = {"games": len(records)}
    if not records:
        return agg

    accs = [a for r in records if (a := _accuracy(r, current_only)) is not None]
    results: Counter = Counter(r.get("player_result") for r in records if r.get("player_result"))
    counts: Counter = Counter()
    motifs: Counter = Counter()
    phase_loss = {"opening": 0.0, "middlegame": 0.0, "endgame": 0.0}
    openings: dict[str, dict] = {}
    by_speed: dict[str, dict] = {}

    for r in records:
        for k, v in (r.get("counts") or {}).items():
            counts[k] += v
        for k, v in (r.get("phase_loss") or {}).items():
            phase_loss[k] = phase_loss.get(k, 0.0) + v
        for m in r.get("mistakes", []):
            motifs.update(m.get("motifs", []))
        op = r.get("opening") or r.get("eco") or "Unknown"
        accuracy = _accuracy(r, current_only)
        st = openings.setdefault(op, {"games": 0, "acc_sum": 0.0, "acc_n": 0})
        st["games"] += 1
        if accuracy is not None:
            st["acc_sum"] += accuracy
            st["acc_n"] += 1
        # Per-mode (bullet/blitz/rapid/...) breakdown, so coaching can apply mode-appropriate
        # expectations and call out where a player's patterns differ by speed.
        sp = r.get("speed") or "unknown"
        sps = by_speed.setdefault(sp, {"games": 0, "acc_sum": 0.0, "acc_n": 0, "blunders": 0})
        sps["games"] += 1
        if accuracy is not None:
            sps["acc_sum"] += accuracy
            sps["acc_n"] += 1
        sps["blunders"] += (r.get("counts") or {}).get("blunder", 0)

    games = len(records)
    agg.update(
        {
            "avg_accuracy": round(sum(accs) / len(accs), 1) if accs else None,
            "results": {k: results.get(k, 0) for k in ("win", "loss", "draw")},
            "mistake_totals": {k: counts.get(k, 0) for k in ("inaccuracy", "mistake", "blunder")},
            "mistakes_per_game": {
                k: round(counts.get(k, 0) / games, 2) for k in ("inaccuracy", "mistake", "blunder")
            },
            "top_motifs": [{"motif": k, "count": v} for k, v in motifs.most_common(8)],
            "phase_loss_total": {k: round(v, 1) for k, v in phase_loss.items()},
            "weakest_phase": max(phase_loss, key=phase_loss.get) if any(phase_loss.values()) else None,
            "by_speed": [
                {
                    "speed": k,
                    "games": v["games"],
                    "avg_accuracy": round(v["acc_sum"] / v["acc_n"], 1) if v["acc_n"] else None,
                    "blunders_per_game": round(v["blunders"] / v["games"], 2) if v["games"] else None,
                }
                for k, v in sorted(by_speed.items(), key=lambda kv: -kv[1]["games"])
            ],
            "openings": sorted(
                (
                    {
                        "opening": k,
                        "games": v["games"],
                        "avg_accuracy": round(v["acc_sum"] / v["acc_n"], 1) if v["acc_n"] else None,
                    }
                    for k, v in openings.items()
                ),
                key=lambda o: -o["games"],
            )[:10],
        }
    )
    return agg


def build_profile(player_id: str, data_dir: Optional[str] = None) -> dict:
    """Build a hybrid coaching profile: a "recent form" sliding window + a "lifetime" view.

    The split lets coaching adapt as a player improves (recent weaknesses surface; old, fixed ones
    fade out of the window). Window sizes come from config: `PROFILE_RECENT_WINDOW` (last N games;
    <=0 = all) and `PROFILE_LIFETIME` (None = all history, positive N = last N, 0 = omit the
    lifetime view so the profile is a pure sliding window). Both recompute from the full history.
    """
    # The user's own profile spans every id their games were stored under (raw handles, "me" from
    # uploads, other capitalisations); anyone else's is just their exact id.
    mine = identity.is_my_player_id(player_id, data_dir)
    records = sorted(
        my_records(data_dir) if mine else load_records(player_id=player_id, data_dir=data_dir),
        key=_played_key,
    )
    profile: dict = {
        "player_id": player_id,
        "display_name": identity.display_name(player_id, data_dir),
        "games_analyzed": len(records),
        "generated_at": _now_iso(),
    }
    if not records:
        return profile

    # Both views must use the same scale, or the update itself would look like a change in form.
    current_only = any(_current_score(r) for r in records)
    recent_n = config.PROFILE_RECENT_WINDOW
    recent_records = records if recent_n <= 0 else records[-recent_n:]
    profile["recent"] = {"window": recent_n if recent_n > 0 else None, **_aggregate(recent_records, current_only)}

    lifetime_n = config.PROFILE_LIFETIME
    if lifetime_n != 0:  # 0 disables the lifetime view (pure sliding window)
        lifetime_records = records if lifetime_n is None else records[-lifetime_n:]
        profile["lifetime"] = _aggregate(lifetime_records, current_only)

    profile["recent_games"] = [
        {
            "date": r.get("date"),
            "opening": r.get("opening") or r.get("eco"),
            "accuracy": _accuracy(r, current_only),
            "result": r.get("player_result"),
            "blunders": (r.get("counts") or {}).get("blunder", 0),
        }
        for r in records[-8:]
    ]
    return profile


def write_profile(player_id: str, data_dir: Optional[str] = None) -> dict:
    profile = build_profile(player_id, data_dir)
    path = _profile_path(player_id, data_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(profile, fh, ensure_ascii=False, indent=2)
    return profile


# --------------------------------------------------------------------------------------
# Public entry points (used by the MCP tools)
# --------------------------------------------------------------------------------------
def record_game(sess: ReviewSession, data_dir: Optional[str] = None) -> dict:
    """Append the game to history and refresh the player's profile cache. Returns the record."""
    with _write_lock:
        record = build_game_record(sess, data_dir)
        append_record(record, data_dir)
        write_profile(record["player_id"], data_dir)
        return record


def get_my_profile(data_dir: Optional[str] = None) -> dict:
    """The configured user's coaching profile, independent of which game is open."""
    return build_profile(identity.my_player_id(data_dir), data_dir)


def get_profile(player_id: Optional[str] = None, data_dir: Optional[str] = None) -> dict:
    """Profile for `player_id`, or for the current session's player when omitted."""
    if player_id is None:
        sess = session_mod.get_session()
        if sess is None:
            return {
                "error": "No player_id given and no game analysed yet.",
                "known_players": list_players(data_dir),
            }
        player_id, _, _ = identity.resolve_identity(sess.headers, sess.player, data_dir)
    return build_profile(player_id, data_dir)
