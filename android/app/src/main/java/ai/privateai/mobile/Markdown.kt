package ai.privateai.mobile

import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import org.commonmark.node.*
import org.commonmark.parser.Parser

internal data class MessageBlock(val body: AnnotatedString, val code: Boolean = false)
private val markdown = Parser.builder().build()

// Rendering is text-only: no HTML execution, external image loads or automatic links.
private fun AnnotatedString.Builder.render(node: Node, depth: Int) {
    if (depth >= 64) { append("…"); return }
    fun children() {
        var child = node.firstChild
        while (child != null) { render(child, depth+1); child = child.next }
    }
    when (node) {
        is Text -> append(node.literal)
        is HtmlInline -> append(node.literal)
        is HtmlBlock -> append(node.literal)
        is SoftLineBreak, is HardLineBreak -> append('\n')
        is Code -> withStyle(SpanStyle(fontFamily=FontFamily.Monospace)) { append(node.literal) }
        is StrongEmphasis, is Heading -> withStyle(SpanStyle(fontWeight=FontWeight.Bold)) { children() }
        is Emphasis -> withStyle(SpanStyle(fontStyle=FontStyle.Italic)) { children() }
        is BlockQuote -> { append("│ "); children() }
        is ThematicBreak -> append("────")
        is Link -> { children(); append(" (${node.destination})") }
        is OrderedList, is BulletList -> {
            var number = (node as? OrderedList)?.markerStartNumber ?: 1
            var item = node.firstChild
            while (item != null) {
                append(if (node is OrderedList) "${number++}. " else "• ")
                render(item, depth+1); item=item.next
                if (item != null) append('\n')
            }
        }
        is FencedCodeBlock -> append(node.literal)
        is IndentedCodeBlock -> append(node.literal)
        else -> { children(); if (node is Paragraph && node.next != null) append('\n') }
    }
}

internal fun markdownBlocks(text: String): List<MessageBlock> = buildList {
    var current = markdown.parse(text).firstChild
    while (current != null) {
        val block = current
        add(MessageBlock(buildAnnotatedString { render(block,0) }, block is FencedCodeBlock || block is IndentedCodeBlock))
        current = block.next
    }
}
