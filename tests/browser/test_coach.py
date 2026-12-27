"""The AI coach tab. The AI itself is a fake server that records what it was asked."""
import pytest

pytest.importorskip("playwright", reason="needs Playwright (pip install playwright)")

from harness import KNIGHT_LOSS, expect, game_at


def ask(board, question):
    form = board.page.locator("#chat-form")
    form.get_by_label("Ask your coach").fill(question)
    form.get_by_role("button", name="Send").click()
    expect(board.page.locator("#chat-messages .pending")).to_have_count(0)  # answered


def messages(board):
    return board.page.locator("#chat-messages .chat-msg")


def asked(outside):
    return outside.ai_prompts[-1][-1]["content"]


def test_a_question_gets_an_answer(opened, outside):
    opened.page.locator("#next-mistake").click()
    opened.shows(game_at(KNIGHT_LOSS))
    opened.panel("AI coach")
    expect(opened.page.locator("#coach-connection")).to_contain_text("Custom model")
    outside.ai_reply = "Because **Nxe5** hangs the knight.\n\n- <b>first</b>\n- second"
    ask(opened, "Why did that lose?")
    expect(messages(opened)).to_have_count(2)
    expect(messages(opened).first).to_have_text("Why did that lose?")
    answer = messages(opened).last
    expect(answer.locator("strong, b")).to_have_text("Nxe5")  # Markdown is rendered, HTML is not
    expect(answer.get_by_role("listitem")).to_have_text(["<b>first</b>", "second"])
    assert "Why did that lose?" in asked(outside) and "Nxe5" in asked(outside)

    outside.ai_reply = "Play Bd5."
    ask(opened, "And what instead?")
    expect(messages(opened).last).to_have_text("Play Bd5.")
    earlier = [m["content"] for m in outside.ai_prompts[-1][:-1]]
    assert any("hangs the knight" in text for text in earlier), "the follow-up lost the conversation"


def test_sending_nothing_asks_the_suggested_question(opened, outside):
    opened.panel("AI coach")
    box = opened.page.locator("#chat-input")
    expect(box).to_have_attribute("placeholder", "What's the best move here?")
    opened.button("Next move", exact=True).click()
    expect(box).to_have_attribute("placeholder", "What's the idea behind e4?")
    opened.page.locator("#next-mistake").click()
    opened.shows(game_at(KNIGHT_LOSS))
    expect(box).to_have_attribute("placeholder", "Why is Nxe5 wrong here?")
    ask(opened, "")
    expect(messages(opened).first).to_have_text("Why is Nxe5 wrong here?")
    assert "Why is Nxe5 wrong here?" in asked(outside)
    expect(messages(opened).last).to_contain_text("Develop your pieces first.")
    opened.play("c4f7")  # a bad move of the user's own
    expect(box).to_have_attribute("placeholder", "Why is Bxf7+ wrong here?")


def test_a_broken_coach_says_so(opened, outside):
    opened.expect_error("/api/chat")
    outside.ai_status = 500
    opened.panel("AI coach")
    ask(opened, "Hello?")
    expect(messages(opened).last).to_contain_text("HTTP 500")
    outside.ai_status = 200
    ask(opened, "Hello again?")
    expect(messages(opened).last).to_contain_text("Develop your pieces first.")


def test_each_game_keeps_its_own_conversation(opened):
    opened.panel("AI coach")
    ask(opened, "About the first game?")
    expect(messages(opened)).to_have_count(2)
    opened.open_saved("Mater", mistakes=1)
    expect(messages(opened)).to_have_count(0)
    opened.open_saved("Rival", mistakes=2)
    expect(messages(opened)).to_have_count(2)
    expect(messages(opened).first).to_have_text("About the first game?")
    opened.reload()
    opened.panel("AI coach")
    expect(messages(opened)).to_have_count(2)


def test_game_summary(board, outside):
    page = board.page
    board.open_saved("Rival", mistakes=2)
    board.panel("AI coach")
    quick = page.locator("#coach")
    expect(quick).to_be_visible()
    outside.ai_reply = "You lost a **knight**, then the queen."
    board.button("Generate game summary").click()
    summary = page.locator("#coach-ai")
    expect(summary).to_contain_text("You lost a knight, then the queen.")
    expect(board.button("Generate game summary")).to_be_hidden()

    expect(quick).to_be_hidden()  # the fuller text takes over
    board.button("Show quick summary").click()
    expect(quick).to_be_visible()
    board.button("Hide quick summary").click()
    expect(quick).to_be_hidden()

    outside.ai_reply = "A second opinion."
    board.button("Regenerate summary").click()
    expect(summary).to_contain_text("A second opinion.")

    count = len(outside.ai_prompts)  # reopening shows the saved text without asking again
    board.open_saved("Mater", mistakes=1)
    expect(summary).to_be_hidden()
    board.open_saved("Rival", mistakes=2)
    expect(summary).to_contain_text("A second opinion.")
    assert len(outside.ai_prompts) == count


def test_the_button_uses_a_summary_written_meanwhile(board, outside):
    board.open_saved("Rival", mistakes=2)
    board.panel("AI coach")
    outside.ai_reply = "Written in another window."
    board.app.post("/api/coach", {})
    count = len(outside.ai_prompts)
    outside.ai_reply = "Written twice."
    board.button("Generate game summary").click()
    expect(board.page.locator("#coach-ai")).to_contain_text("Written in another window.")
    assert len(outside.ai_prompts) == count


def test_a_failed_summary_can_be_tried_again(board, outside):
    board.expect_error("/api/coach")
    board.open_saved("Rival", mistakes=2)
    board.panel("AI coach")
    outside.ai_status = 500
    board.button("Generate game summary").click()
    expect(board.page.locator("#coach-ai")).to_contain_text("HTTP 500")
    outside.ai_status = 200
    board.button("Generate game summary").click()
    expect(board.page.locator("#coach-ai")).to_contain_text("Develop your pieces first.")
