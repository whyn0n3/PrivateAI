package ai.privateai.mobile

import android.content.ContentResolver
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import java.io.ByteArrayOutputStream

data class VisionAttachment(val jpeg: ByteArray, val preview: Bitmap)

fun readVisionImage(resolver: ContentResolver, uri: Uri): VisionAttachment {
    val input = resolver.openInputStream(uri)?.use { stream ->
        val output = ByteArrayOutputStream()
        val buffer = ByteArray(8192)
        while (true) {
            val count = stream.read(buffer)
            if (count < 0) break
            require(output.size() + count <= 16 * 1024 * 1024) { "Изображение больше 16 МиБ" }
            output.write(buffer, 0, count)
        }
        output.toByteArray()
    } ?: error("Изображение недоступно")
    val options = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeByteArray(input, 0, input.size, options)
    require(options.outMimeType in setOf("image/jpeg", "image/png") && options.outHeight > 0 && options.outWidth > 0 &&
        options.outWidth.toLong() * options.outHeight <= 24_000_000) { "Нужен JPEG или PNG до 24 мегапикселей" }
    options.inJustDecodeBounds = false
    options.inSampleSize = 1
    while (maxOf(options.outWidth, options.outHeight) / options.inSampleSize > 1280) options.inSampleSize *= 2
    var bitmap = BitmapFactory.decodeByteArray(input, 0, input.size, options) ?: error("Не удалось прочитать изображение")
    while (true) {
        val output = ByteArrayOutputStream()
        check(bitmap.compress(Bitmap.CompressFormat.JPEG, 80, output)) { "Ошибка кодирования JPEG" }
        if (output.size() <= 144000) {
            val jpeg = output.toByteArray(); bitmap.recycle()
            return VisionAttachment(jpeg, BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size))
        }
        val smaller = Bitmap.createScaledBitmap(bitmap, maxOf(1,bitmap.width*3/4), maxOf(1,bitmap.height*3/4), true)
        bitmap.recycle(); bitmap = smaller
    }
}
