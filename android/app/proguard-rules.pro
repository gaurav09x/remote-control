# R8 rules for the release build.
# The app has no reflection-based libraries, so the defaults are enough.
# Keep the line numbers off for smaller stack traces; the mapping file is
# written to app/build/outputs/mapping/release/mapping.txt for deobfuscation.
-keepattributes SourceFile,LineNumberTable
-renamesourcefileattribute SourceFile
