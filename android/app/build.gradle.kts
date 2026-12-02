plugins { id("com.android.application"); id("org.jetbrains.kotlin.plugin.compose") }
android {
    namespace = "ai.privateai.mobile"
    compileSdk { version = release(37) }
    defaultConfig { applicationId = "ai.privateai.mobile"; minSdk = 26; targetSdk = 37; versionCode = 1; versionName = "0.1.0" }
    buildFeatures { compose = true }
}
dependencies {
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation(platform("androidx.compose:compose-bom:2025.08.01"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.lifecycle:lifecycle-viewmodel-ktx:2.9.2")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
}
