plugins { id("com.android.application"); id("org.jetbrains.kotlin.plugin.compose"); id("com.google.devtools.ksp") }
val releaseTag = providers.environmentVariable("PRIVATEAI_BUILD_TAG").orNull?.removePrefix("v")?.takeIf { it.isNotBlank() }
val beta = releaseTag in listOf("0.1.0-beta.1", "0.1.0-beta.2", "0.1.0-beta.3")
val releaseParts = releaseTag?.let { if (beta) "0.1.0" else it }?.split('.')?.map { it.toInt() }
if (releaseParts != null) require(releaseParts.size == 3 && releaseParts.all { it in 0..999 })
android {
    namespace = "ai.privateai.mobile"
    compileSdk { version = release(37) }
    defaultConfig { applicationId = "ai.privateai.mobile"; minSdk = 26; targetSdk = 37; versionCode = if (beta) 999+releaseTag!!.last().digitToInt() else releaseParts?.let { 3+it[0]*1000000+it[1]*1000+it[2] } ?: 1; versionName = releaseTag ?: "0.1.0" }
    buildFeatures { compose = true }
}
dependencies {
    implementation("org.commonmark:commonmark:0.24.0")
    implementation("androidx.room:room-runtime:2.8.4")
    ksp("androidx.room:room-compiler:2.8.4")
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation(platform("androidx.compose:compose-bom:2025.08.01"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.lifecycle:lifecycle-viewmodel-ktx:2.9.2")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
}
