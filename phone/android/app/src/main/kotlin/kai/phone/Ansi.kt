package kai.phone

/** Pure Kotlin: splits one line with ANSI SGR codes (ESC [ ... m) into styled runs. Other escape codes are dropped. */
object Ansi {
    data class Run(val text: String, val fg: Int? = null, val bg: Int? = null,
                   val bold: Boolean = false, val dim: Boolean = false, val reverse: Boolean = false)

    /** Classic 16 colours as 0xRRGGBB. Index 0-7 normal, 8-15 bright. */
    val PALETTE = intArrayOf(
        0x000000, 0xCD3131, 0x0DBC79, 0xE5E510, 0x2472C8, 0xBC3FBC, 0x11A8CD, 0xE5E5E5,
        0x666666, 0xF14C4C, 0x23D18B, 0xF5F543, 0x3B8EEA, 0xD670D6, 0x29B8DB, 0xFFFFFF)

    private val ESC_ANY = Regex("\u001B\\[([0-9;:?]*)([@-~])|\u001B[^\\[]")

    private fun color256(n: Int): Int = when {
        n < 16 -> PALETTE[n]
        n < 232 -> { val i = n - 16; fun c(v: Int) = if (v == 0) 0 else 55 + v * 40
            (c(i / 36) shl 16) or (c(i / 6 % 6) shl 8) or c(i % 6) }
        else -> { val g = 8 + (n - 232) * 10; (g shl 16) or (g shl 8) or g }
    }

    fun parse(line: String): List<Run> {
        val out = mutableListOf<Run>()
        var fg: Int? = null; var bg: Int? = null
        var bold = false; var dim = false; var rev = false
        var last = 0
        fun emit(to: Int) { if (to > last) out.add(Run(line.substring(last, to), fg, bg, bold, dim, rev)) }
        for (m in ESC_ANY.findAll(line)) {
            emit(m.range.first)
            last = m.range.last + 1
            if (m.groupValues[2] != "m") continue
            val raw = m.groupValues[1].replace("::", ":").replace(':', ';')  // 38:2::R:G:B has an empty colour-space field
            val p = if (raw.isEmpty()) listOf(0) else raw.split(';').map { it.toIntOrNull() ?: 0 }
            var i = 0
            while (i < p.size) {
                val c = p[i]
                when {
                    c == 0 -> { fg = null; bg = null; bold = false; dim = false; rev = false }
                    c == 1 -> bold = true
                    c == 2 -> dim = true
                    c == 22 -> { bold = false; dim = false }
                    c == 7 -> rev = true
                    c == 27 -> rev = false
                    c in 30..37 -> fg = PALETTE[c - 30]
                    c in 90..97 -> fg = PALETTE[c - 90 + 8]
                    c == 39 -> fg = null
                    c in 40..47 -> bg = PALETTE[c - 40]
                    c in 100..107 -> bg = PALETTE[c - 100 + 8]
                    c == 49 -> bg = null
                    (c == 38 || c == 48) && i + 2 < p.size && p[i + 1] == 5 -> {
                        val v = color256(p[i + 2].coerceIn(0, 255)); if (c == 38) fg = v else bg = v; i += 2
                    }
                    (c == 38 || c == 48) && i + 4 < p.size && p[i + 1] == 2 -> {
                        val v = ((p[i + 2] and 255) shl 16) or ((p[i + 3] and 255) shl 8) or (p[i + 4] and 255)
                        if (c == 38) fg = v else bg = v; i += 4
                    }
                }
                i++
            }
        }
        emit(line.length)
        return out
    }
}
