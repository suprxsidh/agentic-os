package kai.phone

/** Pure Kotlin: a small markdown reader for chat text. It never throws; bad markup stays literal text. */
sealed interface MdInline {
    data class Text(val text: String) : MdInline
    data class Bold(val children: List<MdInline>) : MdInline
    data class Italic(val children: List<MdInline>) : MdInline
    data class Code(val text: String) : MdInline
}

sealed interface MdBlock {
    data class Heading(val level: Int, val inlines: List<MdInline>) : MdBlock
    data class Paragraph(val inlines: List<MdInline>) : MdBlock
    data class CodeBlock(val lang: String, val text: String) : MdBlock
    data class ListBlock(val ordered: Boolean, val start: Int, val items: List<List<MdBlock>>) : MdBlock
    data class Table(val header: List<String>, val rows: List<List<String>>) : MdBlock
}

object Markdown {
    private val HEADING = Regex("^\\s{0,3}(#{1,6})\\s+(.*)$")
    private val LIST_ITEM = Regex("^(\\s*)([-*+]|\\d{1,9}[.)])\\s+(.*)$")
    private val SEP_CELL = Regex("^:?-+:?$")
    /** A table separator row such as `|---|:-:|`. Plain loops: a regex on long input can overflow the stack. */
    private fun isTableSep(l: String): Boolean {
        if (!l.contains('|') || !l.contains('-')) return false
        val cs = cells(l)
        return cs.isNotEmpty() && cs.all { SEP_CELL.matches(it) }
    }

    fun parse(text: String): List<MdBlock> =
        try { blocks(text.replace("\r\n", "\n").replace('\r', '\n').split('\n')) }
        catch (e: Throwable) { listOf(MdBlock.Paragraph(listOf(MdInline.Text(text)))) }

    private fun isFence(l: String) = l.trimStart().startsWith("```")
    private fun isTableStart(lines: List<String>, i: Int) =
        i + 1 < lines.size && lines[i].contains('|') && lines[i + 1].contains('|') && isTableSep(lines[i + 1])
    private fun startsBlock(lines: List<String>, i: Int): Boolean {
        val l = lines[i]
        return isFence(l) || HEADING.matches(l) || LIST_ITEM.matches(l) || isTableStart(lines, i)
    }

    private fun blocks(lines: List<String>): List<MdBlock> {
        val out = mutableListOf<MdBlock>()
        var i = 0
        while (i < lines.size) {
            val line = lines[i]
            if (line.isBlank()) { i++; continue }
            if (isFence(line)) {
                val lang = line.trim().trimStart('`').trim().substringBefore(' ')
                val body = mutableListOf<String>()
                i++
                while (i < lines.size && !lines[i].trimStart().startsWith("```")) { body.add(lines[i]); i++ }
                if (i < lines.size) i++   // closing fence
                out.add(MdBlock.CodeBlock(lang, body.joinToString("\n")))
                continue
            }
            val h = HEADING.matchEntire(line)
            if (h != null) {
                out.add(MdBlock.Heading(minOf(h.groupValues[1].length, 3), inlines(h.groupValues[2].trimEnd().trimEnd('#').trimEnd())))
                i++; continue
            }
            if (isTableStart(lines, i)) {
                val header = cells(line)
                i += 2
                val rows = mutableListOf<List<String>>()
                while (i < lines.size && lines[i].isNotBlank() && lines[i].contains('|')) { rows.add(cells(lines[i])); i++ }
                out.add(MdBlock.Table(header, rows))
                continue
            }
            val li = LIST_ITEM.matchEntire(line)
            if (li != null) { i = list(lines, i, li, out); continue }
            val para = mutableListOf(line.trim())
            i++
            while (i < lines.size && lines[i].isNotBlank() && !startsBlock(lines, i)) { para.add(lines[i].trim()); i++ }
            out.add(MdBlock.Paragraph(inlines(para.joinToString("\n"))))
        }
        return out
    }

    private fun list(lines: List<String>, from: Int, first: MatchResult, out: MutableList<MdBlock>): Int {
        val base = first.groupValues[1].length
        val ordered = first.groupValues[2].first().isDigit()
        val start = if (ordered) first.groupValues[2].takeWhile { it.isDigit() }.toIntOrNull() ?: 1 else 1
        val items = mutableListOf<List<MdBlock>>()
        var cur: MutableList<String>? = null
        fun flush() { cur?.let { items.add(blocks(it)) }; cur = null }
        var i = from
        while (i < lines.size) {
            val l = lines[i]
            if (l.isBlank()) {
                // A blank line continues the list only when the next non-blank line belongs to it.
                var j = i + 1
                while (j < lines.size && lines[j].isBlank()) j++
                if (j >= lines.size) { i = j; break }
                val m = LIST_ITEM.matchEntire(lines[j])
                val indent = lines[j].length - lines[j].trimStart().length
                val belongs = indent > base || (m != null && indent == base && m.groupValues[2].first().isDigit() == ordered)
                if (!belongs) break
                cur?.add("")
                i = j; continue
            }
            val m = LIST_ITEM.matchEntire(l)
            val indent = l.length - l.trimStart().length
            if (m != null && indent <= base + 1) {
                if (m.groupValues[2].first().isDigit() != ordered) break
                flush()
                cur = mutableListOf(m.groupValues[3])
            } else if (indent > base && cur != null) {
                cur!!.add(l.substring(minOf(indent, base + 2)))
            } else if (cur != null && !startsBlock(lines, i) && indent >= base) {
                cur!!.add(l.trim())   // lazy continuation of the item text
            } else break
            i++
        }
        flush()
        out.add(MdBlock.ListBlock(ordered, start, items))
        return i
    }

    private fun cells(line: String): List<String> {
        var s = line.trim()
        if (s.startsWith("|")) s = s.substring(1)
        if (s.endsWith("|")) s = s.dropLast(1)
        return s.split('|').map { it.trim() }
    }

    fun tableText(t: MdBlock.Table): String {
        val all = listOf(t.header) + t.rows
        val cols = all.maxOf { it.size }
        val widths = IntArray(cols) { c -> all.maxOf { r -> r.getOrNull(c)?.length ?: 0 }.coerceAtLeast(1) }
        fun row(r: List<String>) = (0 until cols).joinToString(" | ") { c -> (r.getOrNull(c) ?: "").padEnd(widths[c]) }.trimEnd()
        val sep = widths.joinToString("-+-") { "-".repeat(it) }
        return buildString {
            append(row(t.header)).append('\n').append(sep)
            for (r in t.rows) append('\n').append(row(r))
        }
    }

    // ---- inline ----

    private fun inlines(s: String): List<MdInline> =
        try { merge(inl(s)) } catch (e: Throwable) { listOf(MdInline.Text(s)) }

    private fun merge(xs: List<MdInline>): List<MdInline> {
        val out = mutableListOf<MdInline>()
        for (x in xs) {
            val last = out.lastOrNull()
            if (x is MdInline.Text && last is MdInline.Text) out[out.lastIndex] = MdInline.Text(last.text + x.text)
            else if (!(x is MdInline.Text && x.text.isEmpty())) out.add(x)
        }
        return out
    }

    private fun isWord(c: Char?) = c != null && (c.isLetterOrDigit())

    private fun inl(s: String): List<MdInline> {
        val out = mutableListOf<MdInline>()
        val buf = StringBuilder()
        fun flush() { if (buf.isNotEmpty()) { out.add(MdInline.Text(buf.toString())); buf.clear() } }
        var i = 0
        while (i < s.length) {
            val c = s[i]
            if (c == '\\' && i + 1 < s.length && s[i + 1] in "*_`\\") { buf.append(s[i + 1]); i += 2; continue }
            if (c == '`') {
                var n = 0
                while (i + n < s.length && s[i + n] == '`') n++
                val close = s.indexOf("`".repeat(n), i + n)
                if (close > i + n) {
                    flush(); out.add(MdInline.Code(s.substring(i + n, close).trim())); i = close + n; continue
                }
                buf.append("`".repeat(n)); i += n; continue
            }
            if (c == '*' || c == '_') {
                val dbl = i + 1 < s.length && s[i + 1] == c
                val prev = if (i > 0) s[i - 1] else null
                if (dbl) {
                    val close = findClose(s, i + 2, "$c$c")
                    val okOpen = i + 2 < s.length && !s[i + 2].isWhitespace() && (c == '*' || !isWord(prev))
                    if (okOpen && close > i + 2 && !s[close - 1].isWhitespace() &&
                        (c == '*' || !isWord(s.getOrNull(close + 2)))) {
                        flush(); out.add(MdInline.Bold(inl(s.substring(i + 2, close)))); i = close + 2; continue
                    }
                    buf.append(c).append(c); i += 2; continue
                }
                val okOpen = i + 1 < s.length && !s[i + 1].isWhitespace() && s[i + 1] != c && (c == '*' || !isWord(prev))
                if (okOpen) {
                    val close = findClose(s, i + 1, c.toString())
                    if (close > i + 1 && !s[close - 1].isWhitespace() && (c == '*' || !isWord(s.getOrNull(close + 1)))) {
                        flush(); out.add(MdInline.Italic(inl(s.substring(i + 1, close)))); i = close + 1; continue
                    }
                }
                buf.append(c); i++; continue
            }
            buf.append(c); i++
        }
        flush()
        return out
    }

    /** Index of the next closing marker at or after [from], skipping code spans and (for single) doubles. */
    private fun findClose(s: String, from: Int, marker: String): Int {
        var i = from
        while (i < s.length) {
            val c = s[i]
            if (c == '`') { val e = s.indexOf('`', i + 1); if (e < 0) return -1; i = e + 1; continue }
            if (c == '\\') { i += 2; continue }
            if (s.startsWith(marker, i)) {
                if (marker.length == 1 && i + 1 < s.length && s[i + 1] == marker[0]) { i += 2; continue }
                return i
            }
            i++
        }
        return -1
    }
}
