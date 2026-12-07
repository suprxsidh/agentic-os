package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MarkdownTest {
    private fun para(text: String): List<MdInline> =
        (Markdown.parse(text).single() as MdBlock.Paragraph).inlines

    private fun flat(inlines: List<MdInline>): String = inlines.joinToString("") {
        when (it) {
            is MdInline.Text -> it.text
            is MdInline.Bold -> flat(it.children)
            is MdInline.Italic -> flat(it.children)
            is MdInline.Code -> it.text
        }
    }

    @Test fun plainParagraph() {
        assertEquals(listOf<MdInline>(MdInline.Text("hello world")), para("hello world"))
    }

    @Test fun bold() {
        val i = para("a **b** c")
        assertEquals(listOf(MdInline.Text("a "), MdInline.Bold(listOf(MdInline.Text("b"))), MdInline.Text(" c")), i)
    }

    @Test fun italic() {
        val i = para("a *b* c")
        assertEquals(listOf(MdInline.Text("a "), MdInline.Italic(listOf(MdInline.Text("b"))), MdInline.Text(" c")), i)
    }

    @Test fun inlineCode() {
        val i = para("run `ls -la` now")
        assertEquals(listOf(MdInline.Text("run "), MdInline.Code("ls -la"), MdInline.Text(" now")), i)
    }

    @Test fun codeKeepsStarsLiteral() {
        val i = para("see `a * b * c` ok")
        assertTrue(i.any { it is MdInline.Code && it.text == "a * b * c" })
        assertFalse(i.any { it is MdInline.Italic })
    }

    @Test fun strayStarStaysText() {
        val i = para("price is 5 * 3")
        assertTrue(i.all { it is MdInline.Text })
        assertEquals("price is 5 * 3", flat(i))
    }

    @Test fun unclosedBoldStaysText() {
        val i = para("an **unclosed bold")
        assertFalse(i.any { it is MdInline.Bold })
        assertTrue(flat(i).contains("unclosed bold"))
        assertTrue(flat(i).contains("*"))
    }

    @Test fun headingsOneToThree() {
        val b = Markdown.parse("# One\n\n## Two\n\n### Three")
        val h = b.filterIsInstance<MdBlock.Heading>()
        assertEquals(listOf(1, 2, 3), h.map { it.level })
        assertEquals(listOf("One", "Two", "Three"), h.map { flat(it.inlines) })
    }

    @Test fun unorderedList() {
        val l = Markdown.parse("- a\n- b\n- c").single() as MdBlock.ListBlock
        assertFalse(l.ordered)
        assertEquals(3, l.items.size)
    }

    @Test fun orderedListStartNumber() {
        val l = Markdown.parse("3. a\n4. b\n5. c").single() as MdBlock.ListBlock
        assertTrue(l.ordered)
        assertEquals(3, l.start)
        assertEquals(3, l.items.size)
    }

    @Test fun orderedListStartsAtOne() {
        val l = Markdown.parse("1. a\n2. b").single() as MdBlock.ListBlock
        assertEquals(1, l.start)
    }

    @Test fun nestedListTwoSpaces() {
        val l = Markdown.parse("- a\n  - b\n  - c\n- d").single() as MdBlock.ListBlock
        assertEquals(2, l.items.size)
        val inner = l.items[0].filterIsInstance<MdBlock.ListBlock>().single()
        assertEquals(2, inner.items.size)
        assertTrue(l.items[1].none { it is MdBlock.ListBlock })
    }

    @Test fun listItemEmphasis() {
        val l = Markdown.parse("- **bold** item").single() as MdBlock.ListBlock
        val p = l.items[0].first() as MdBlock.Paragraph
        assertTrue(p.inlines.any { it is MdInline.Bold })
    }

    @Test fun fencedCodeWithLang() {
        val c = Markdown.parse("```kotlin\nval x = 1\nval y = 2\n```").single() as MdBlock.CodeBlock
        assertEquals("kotlin", c.lang)
        assertEquals("val x = 1\nval y = 2", c.text.trimEnd('\n'))
    }

    @Test fun fencedCodeWithoutLang() {
        val c = Markdown.parse("```\nplain\n```").single() as MdBlock.CodeBlock
        assertEquals("", c.lang)
        assertEquals("plain", c.text.trimEnd('\n'))
    }

    @Test fun fencedCodeKeepsMarkdownLiteral() {
        val c = Markdown.parse("```\n**not bold** # not heading\n```").single() as MdBlock.CodeBlock
        assertTrue(c.text.contains("**not bold** # not heading"))
    }

    @Test fun unclosedFenceRunsToEnd() {
        val b = Markdown.parse("before\n\n```py\nx = 1\ny = 2")
        val c = b.filterIsInstance<MdBlock.CodeBlock>().single()
        assertEquals("py", c.lang)
        assertTrue(c.text.contains("x = 1") && c.text.contains("y = 2"))
    }

    @Test fun textAroundFence() {
        val b = Markdown.parse("before\n\n```\ncode\n```\n\nafter")
        assertEquals(3, b.size)
        assertTrue(b[0] is MdBlock.Paragraph && b[1] is MdBlock.CodeBlock && b[2] is MdBlock.Paragraph)
    }

    @Test fun pipeTable() {
        val t = Markdown.parse("| a | b |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |").single() as MdBlock.Table
        assertEquals(listOf("a", "b"), t.header)
        assertEquals(listOf(listOf("1", "2"), listOf("3", "4")), t.rows)
    }

    @Test fun tableTextHasEveryCell() {
        val t = Markdown.parse("| name | value |\n|---|---|\n| alpha | 10 |").single() as MdBlock.Table
        val s = Markdown.tableText(t)
        for (cell in listOf("name", "value", "alpha", "10")) assertTrue(cell, s.contains(cell))
        assertTrue(s.lines().size >= 2)
    }

    @Test fun parseNeverThrows() {
        val odd = listOf(
            "", " ", "\n\n\n", "`", "``", "```", "``````", "`".repeat(50), "~~~", "*", "**", "***", "****",
            "|", "| |", "|---|", "#", "######## too deep", "- ", "1.", "99999999999999999999. x",
            "[", "](", "<", "\u0000\u001b[", "a\r\nb\rc",
            "*".repeat(10_000), "`".repeat(10_000), "|".repeat(10_000), "- ".repeat(5_000),
            "a **b *c** d* e ".repeat(700), "```\n".repeat(2_500),
        )
        for (s in odd) {
            Markdown.parse(s)
        }
    }

    @Test fun tenThousandCharsOfProse() {
        val s = "word ".repeat(2_000)
        val b = Markdown.parse(s)
        assertTrue(b.isNotEmpty())
        assertTrue(b.joinToString("") { (it as? MdBlock.Paragraph)?.let { p -> flat(p.inlines) } ?: "" }.length >= 9_000)
    }

    @Test fun emptyGivesNoBlocks() {
        assertTrue(Markdown.parse("").isEmpty())
    }
}
