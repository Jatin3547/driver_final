plugins { id("com.android.application"); kotlin("android") }

android { namespace = "com.fleetguard.gpstracker"; compileSdk = 35
    defaultConfig { applicationId = "com.fleetguard.gpstracker"; minSdk = 26; targetSdk = 35; versionCode = 1; versionName = "1.0" }
}

tasks.withType<org.jetbrains.kotlin.gradle.tasks.KotlinCompile>().configureEach {
    kotlinOptions.jvmTarget = "1.8"
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.activity:activity-ktx:1.10.0")
    implementation("com.google.android.gms:play-services-location:21.3.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
}
