package ai.privateai.mobile

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import org.json.JSONObject
import androidx.room.Room

class SessionVault(context: Context) {
    private val prefs = context.getSharedPreferences("session", Context.MODE_PRIVATE)
    private val legacy = context.getSharedPreferences("encrypted_history", Context.MODE_PRIVATE)
    private val history by lazy {
        val db = Room.databaseBuilder(context.applicationContext, HistoryDatabase::class.java, "history.db").build()
        try {
            if (legacy.all.isNotEmpty()) {
                db.runInTransaction { legacy.all.forEach { (id, data) ->
                    if (data is String) db.entries().put(CachedEntry(id, data))
                } }
                check(legacy.edit().clear().commit())
            }
            db
        } catch (error: Exception) { db.close(); throw error }
    }
    private val alias = "privateai.session.v1"
    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(alias, null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").run {
            init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
            generateKey()
        }
    }
    fun save(base: String, token: String) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, key()) }
        val sealed = cipher.doFinal(JSONObject().put("base", base).put("token", token).toString().toByteArray())
        prefs.edit().putString("iv", Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
            .putString("data", Base64.encodeToString(sealed, Base64.NO_WRAP)).apply()
    }
    fun restore(): Pair<String, String>? {
        val data = prefs.getString("data", null) ?: return null
        return try {
            val iv = Base64.decode(prefs.getString("iv", ""), Base64.DEFAULT)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, iv)) }
            val saved = JSONObject(String(cipher.doFinal(Base64.decode(data, Base64.DEFAULT)), Charsets.UTF_8))
            saved.getString("base") to saved.getString("token")
        } catch (_: Exception) { prefs.edit().clear().apply(); null }
    }
    // Cache entries belong to the active session and are removed before accepting another account.
    // AAD binds ciphertext to its index or conversation ID; no plaintext titles/messages on disk.
    fun cachePut(id: String, text: String) {
        val plain = text.toByteArray(Charsets.UTF_8)
        if (plain.size > 256 * 1024) { history.entries().remove(id); return }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, key()); updateAAD(id.toByteArray()) }
        val encoded = Base64.encodeToString(cipher.iv + cipher.doFinal(plain), Base64.NO_WRAP)
        history.entries().put(CachedEntry(id, encoded))
    }
    fun cacheGet(id: String): String? {
        val encoded = history.entries().get(id) ?: return null
        return try {
            val bytes = Base64.decode(encoded,Base64.NO_WRAP)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply {
                init(Cipher.DECRYPT_MODE,key(),GCMParameterSpec(128,bytes,0,12)); updateAAD(id.toByteArray())
            }
            String(cipher.doFinal(bytes,12,bytes.size-12),Charsets.UTF_8)
        } catch (_: Exception) { history.entries().remove(id); null }
    }
    fun keepChats(ids: Set<String>) {
        history.entries().retain((ids + "index").toList())
    }
    fun clearCache() { history.entries().clear() }
    fun clear() { prefs.edit().clear().commit(); clearCache() }
}
