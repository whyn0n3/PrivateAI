package ai.privateai.mobile

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

fun obsidianColors(theme: Int): ColorScheme {
    val accent = Color(0xFFA99AF8)
    if (theme == 1) return lightColorScheme(primary = Color(0xFF55458D), background = Color(0xFFFAFAFC),
        surface = Color.White, surfaceVariant = Color(0xFFEFEEF4), onSurfaceVariant = Color(0xFF575763))
    return darkColorScheme(primary = accent, onPrimary = Color(0xFF171420),
        background = if (theme == 2) Color.Black else Color(0xFF0A0B0E), surface = Color(0xFF14161C),
        surfaceVariant = Color(0xFF1B1D25), surfaceContainer = Color(0xFF1B1D25),
        onBackground = Color(0xFFF1F1F4), onSurface = Color(0xFFF1F1F4), onSurfaceVariant = Color(0xFF92949F),
        outline = Color(0xFF92949F), outlineVariant = Color(0xFF292C35), error = Color(0xFFF08093))
}

enum class Glyph { History, Plus, Send, Settings }

@Composable
fun NavGlyph(glyph: Glyph, label: String) {
    val ink = LocalContentColor.current
    Canvas(Modifier.size(22.dp).semantics { contentDescription = label }) {
        fun line(x: Float, y: Float, endX: Float, endY: Float) = drawLine(ink,
            Offset(size.width*x, size.height*y), Offset(size.width*endX, size.height*endY),
            1.8.dp.toPx(), StrokeCap.Round)
        when (glyph) {
            Glyph.History -> { line(.12f,.32f,.88f,.32f); line(.12f,.66f,.65f,.66f) }
            Glyph.Plus -> { line(.15f,.5f,.85f,.5f); line(.5f,.15f,.5f,.85f) }
            Glyph.Send -> { line(.5f,.85f,.5f,.15f); line(.5f,.15f,.2f,.47f); line(.5f,.15f,.8f,.47f) }
            Glyph.Settings -> { line(.1f,.32f,.9f,.32f); line(.65f,.2f,.65f,.44f); line(.1f,.68f,.9f,.68f); line(.35f,.56f,.35f,.8f) }
        }
    }
}
