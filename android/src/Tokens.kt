package app.autodex

import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * A secret at rest (the session token, or one waiting to be revoked): AES-256-GCM under a non-exportable Android Keystore
 * key, stored as base64(IV || ciphertext+tag) in app-private preferences. The plaintext lives only in memory.
 *
 * Key invalidation, a missing key (e.g. preferences restored onto another device), or a corrupted blob all make the value
 * unreadable. That is handled by forgetting it: the user signs in again. Nothing is ever logged.
 */
class SecretStore(private val prefs: SharedPreferences, private val name: String) {
    /** Preference key of the encrypted blob; never the legacy plaintext key "token". */
    private val key = "$name.enc"
    private companion object {
        const val ALIAS = "autodex-secrets-v1"
        const val GCM = "AES/GCM/NoPadding"
        const val LEGACY = "token" // plaintext copy kept by versions before this one
    }
    private var loaded = false
    private var cached: String? = null

    private fun key(create: Boolean): SecretKey? {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        if (!create) return null
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256).setRandomizedEncryptionRequired(true).build())
        }.generateKey()
    }

    /** Binds a blob to its slot, so a "revoke" blob cannot be swapped in as the live token. */
    private fun aad() = "autodex:$name".toByteArray()

    @Synchronized fun get(): String? {
        if (loaded) return cached
        loaded = true
        if (name == "token") prefs.getString(LEGACY, null)?.let { set(it); return it } // one-time migration
        val blob = prefs.getString(key, null) ?: return null
        cached = try {
            val b = Base64.decode(blob, Base64.NO_WRAP)
            require(b.size > 12 + 16)
            val c = Cipher.getInstance(GCM)
            c.init(Cipher.DECRYPT_MODE, key(false) ?: throw java.security.GeneralSecurityException("no key"), GCMParameterSpec(128, b, 0, 12))
            c.updateAAD(aad())
            String(c.doFinal(b, 12, b.size - 12), Charsets.UTF_8)
        } catch (_: Exception) {
            // KeyPermanentlyInvalidatedException, AEADBadTagException, a lost key or bad base64: the value is gone.
            prefs.edit().remove(key).commit(); null
        }
        return cached
    }

    /** If the Keystore refuses (broken firmware), the value is kept in memory only: never written in plaintext. */
    @Synchronized fun set(v: String) {
        cached = v; loaded = true
        val e = prefs.edit()
        if (name == "token") e.remove(LEGACY)
        try {
            val c = Cipher.getInstance(GCM)
            c.init(Cipher.ENCRYPT_MODE, key(true))
            c.updateAAD(aad())
            val ct = c.doFinal(v.toByteArray(Charsets.UTF_8))
            e.putString(key, Base64.encodeToString(c.iv + ct, Base64.NO_WRAP))
        } catch (_: Exception) { e.remove(key) }
        e.commit()
    }

    @Synchronized fun clear() { cached = null; loaded = true; prefs.edit().remove(key).apply { if (name == "token") remove(LEGACY) }.commit() }
}
