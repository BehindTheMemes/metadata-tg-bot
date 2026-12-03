from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from metabot.metadata import FileCard
from metabot.storage import finish_history_clear, init_db, list_files, prepare_history_clear, save_card


def test_clear_only_confirmed_files_of_the_owner(history_db: Path) -> None:
    request = prepare_history_clear(history_db, 1)
    assert request is not None
    token, count = request
    assert count == 6
    init_db(history_db)  # подтверждение может прийти после перезапуска
    assert finish_history_clear(history_db, 2, token, delete=True) is None
    new_number = save_card(history_db, user_id=1, chat_id=1, message_id=100,
                           uploaded_at=datetime.now(UTC), card=FileCard("new.pdf", 1))
    assert finish_history_clear(history_db, 1, token, delete=True) == 6
    assert [(row.id, row.name) for row in list_files(history_db, 1)[0]] == [(new_number, "new.pdf")]
    assert finish_history_clear(history_db, 1, token, delete=True) is None
    assert [row.name for row in list_files(history_db, 2)[0]] == ["report.pdf"]


def test_replaced_and_cancelled_buttons_cannot_clear(history_db: Path) -> None:
    old = prepare_history_clear(history_db, 1)
    new = prepare_history_clear(history_db, 1)
    assert old and new and old[0] != new[0]
    assert finish_history_clear(history_db, 1, old[0], delete=True) is None
    assert finish_history_clear(history_db, 1, new[0], delete=False) == 0
    assert finish_history_clear(history_db, 1, new[0], delete=True) is None
    assert len(list_files(history_db, 1)[0]) == 6


def test_double_confirmation_and_number_after_clear(history_db: Path) -> None:
    request = prepare_history_clear(history_db, 1)
    assert request is not None
    token, count = request

    def clear() -> int | None:
        return finish_history_clear(history_db, 1, token, delete=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(clear) for _ in range(2)]
        assert {job.result() for job in futures} == {None, count}
    assert prepare_history_clear(history_db, 1) is None
    number = save_card(history_db, user_id=1, chat_id=1, message_id=200,
                       uploaded_at=datetime.now(UTC), card=FileCard("again.pdf", 1))
    assert number == 1
    assert finish_history_clear(history_db, 1, token, delete=True) is None
    assert [row.name for row in list_files(history_db, 1)[0]] == ["again.pdf"]
