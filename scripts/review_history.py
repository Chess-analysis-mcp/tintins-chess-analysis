"""Refresh local reviews using the current engine and scoring settings. No AI or network."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.core import analysis_cache, engine, game_analysis, history, settings


def main() -> int:
    settings.apply_saved()
    games = [row for row in history.history_rows() if row["has_pgn"]]
    failed = 0
    try:
        for i, row in enumerate(games, 1):
            pgn, side = row["pgn"], row["reviewed_side"]
            try:
                session = analysis_cache.load(pgn, side)
                if session is None:
                    session = game_analysis.analyze_game(pgn, player=side)
                    analysis_cache.store(session)
                elif (session.performance.get(side) == row.get("performance")
                      and row["accuracy"] == getattr(session, f"accuracy_{side}")):
                    continue
                history.record_game(session)
                print(f"{i}/{len(games)} reviewed at depth {session.sweep_depth}", flush=True)
            except Exception as exc:
                failed += 1
                print(f"Skipped {row['game_id']}: {exc}", file=sys.stderr)
    finally:
        engine.shutdown()
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
