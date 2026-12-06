package ai.privateai.mobile

import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.content.FileProvider
import okhttp3.Response
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest

data class MobileRelease(val version: String, val notes: String, val bytes: Long, val sha256: String) {
    companion object {
        fun parse(json: JSONObject): MobileRelease {
            val version = json.getString("version"); val apk = json.getJSONObject("android")
            require(version in listOf("0.1.0-beta.1", "0.1.0-beta.2", "0.1.0-beta.3") || Regex("(0|[1-9][0-9]{0,2})(\\.(0|[1-9][0-9]{0,2})){2}").matches(version))
            val size=apk.getLong("size"); val hash=apk.getString("sha256")
            require(size in 1..536870912L && Regex("[a-f0-9]{64}").matches(hash))
            return MobileRelease(version,json.getString("changelog").take(32768),size,hash)
        }
    }
}

@Suppress("DEPRECATION")
fun verifiedApk(context: Context, response: Response, release: MobileRelease): File {
    val dir=File(context.cacheDir,"updates").apply { mkdirs() }
    // PackageManager parses archives by their .apk extension on some API levels.
    val tmp=File.createTempFile("privateai-",".apk",dir)
    try {
        require(response.isSuccessful) { "HTTP ${response.code}" }
        val digest=MessageDigest.getInstance("SHA-256"); var written=0L
        response.body!!.byteStream().use { input -> tmp.outputStream().use { out ->
            val buffer=ByteArray(65536)
            while (true) {
                val n=input.read(buffer); if (n<0) break
                written+=n; require(written<=release.bytes) { "Неверный размер APK" }
                digest.update(buffer,0,n); out.write(buffer,0,n)
            }
        } }
        require(written==release.bytes && digest.digest().joinToString("") { "%02x".format(it) }==release.sha256) { "SHA-256 не совпал" }
        val pm=context.packageManager
        val flags=if (Build.VERSION.SDK_INT>=28) PackageManager.GET_SIGNING_CERTIFICATES else PackageManager.GET_SIGNATURES
        val installed=pm.getPackageInfo(context.packageName,flags)
        val candidate=pm.getPackageArchiveInfo(tmp.path,flags) ?: error("Некорректный APK")
        require(candidate.packageName==context.packageName && candidate.versionName==release.version) { "Имя пакета или версия не совпали" }
        val newer=if (Build.VERSION.SDK_INT>=28) candidate.longVersionCode>installed.longVersionCode else candidate.versionCode>installed.versionCode
        require(newer) { "Установлена такая же или более новая версия" }
        fun signers(info: android.content.pm.PackageInfo) = (if (Build.VERSION.SDK_INT>=28) info.signingInfo?.apkContentsSigners else info.signatures)?.map { it.toCharsString() }?.toSet().orEmpty()
        val trusted=signers(installed)
        require(trusted.isNotEmpty() && trusted==signers(candidate)) { "Издатель отличается от установленного приложения" }
        val result=File(dir,"verified.apk")
        android.system.Os.rename(tmp.path,result.path)
        return result
    } finally { tmp.delete() }
}

fun installerIntent(context: Context, file: File): Intent {
    val uri=FileProvider.getUriForFile(context,context.packageName+".updates",file)
    return Intent(Intent.ACTION_VIEW).setDataAndType(uri,"application/vnd.android.package-archive")
        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
}
