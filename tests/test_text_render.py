from agentic_os.ui.text_render import render_md_block, render_md_line


def test_bold_and_em_render():
    assert render_md_line("**big** and *small*") == (
        "<strong>big</strong> and <em>small</em>"
    )


def test_bullet_becomes_dot():
    assert render_md_line("- rotate creds") == "• rotate creds"


def test_escapes_before_emphasis():
    assert render_md_line("<script>alert(1)</script>") == (
        "&lt;script&gt;alert(1)&lt;/script&gt;"
    )
    # emphasis still applies to escaped text
    assert render_md_line("**<b>**") == "<strong>&lt;b&gt;</strong>"


def test_block_one_div_per_line_blankline_preserved():
    assert render_md_block("**a**\n\n- b") == (
        "<div><strong>a</strong></div><div><br></div><div>• b</div>"
    )
