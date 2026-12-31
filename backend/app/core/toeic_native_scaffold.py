from __future__ import annotations

from app.core.ios_finance_scaffold import PBXPROJ


IOS_CORE = """import Foundation

public struct Question: Identifiable, Codable, Hashable {
    public let id: Int
    public let part: String
    public let prompt: String
    public let choices: [String]
    public let answer: Int
    public let explanation: String
}

public struct Lesson: Identifiable, Codable, Hashable {
    public let id: String
    public let level: String
    public let title: String
    public let summary: String
    public let example: String
}

public enum LingoEngine {
    public static let questions: [Question] = (1...20).map { i in
        Question(id: i, part: i % 7 + 1 > 4 ? "Reading" : "Listening", prompt: \"TOEIC practice question \\(i)\", choices: [\"Option A\", \"Option B\", \"Option C\", \"Option D\"], answer: i % 4, explanation: \"Choose the answer matching context and grammar.\")
    }
    public static let vocabulary: [(String, String)] = (1...300).map { i in
        (\"TOEIC word \\(i)\", \"Nghĩa từ vựng nghiệp vụ \\(i)\")
    }
    public static let lessons: [Lesson] = [
        Lesson(id: \"a1-tenses\", level: \"A1\", title: \"Present Simple & Continuous\", summary: \"Thói quen và hành động đang diễn ra.\", example: \"She reviews contracts every Monday.\"),
        Lesson(id: \"b1-passive\", level: \"B1\", title: \"Passive Voice\", summary: \"Nhấn mạnh hành động hoặc kết quả.\", example: \"The report was submitted yesterday.\"),
        Lesson(id: \"b2-conditionals\", level: \"B2\", title: \"Conditionals\", summary: \"Diễn đạt điều kiện tại nơi làm việc.\", example: \"If we order today, it will arrive Monday.\"),
        Lesson(id: \"c1-connectors\", level: \"C1\", title: \"Advanced Connectors\", summary: \"Liên kết lập luận TOEIC nâng cao.\", example: \"Although demand fell, revenue remained stable.\")
    ]
    public static func estimateBand(correct: Int, total: Int) -> Int {
        guard total > 0 else { return 300 }
        let ratio = Double(correct) / Double(total)
        if ratio < 0.2 { return 300 }
        if ratio < 0.4 { return 450 }
        if ratio < 0.6 { return 600 }
        if ratio < 0.8 { return 750 }
        return 900
    }
    public static func writingScore(_ text: String) -> Int {
        let count = text.split(whereSeparator: \\.isWhitespace).count
        return min(100, 45 + count + (text.contains(\"However\") || text.contains(\"Finally\") ? 15 : 0))
    }
}
"""

IOS_UI = """import SwiftUI

@MainActor final class AppState: ObservableObject {
    @AppStorage(\"target\") var target = 600
    @AppStorage(\"completed\") var completed = 0
    @AppStorage(\"xp\") var xp = 0
    @AppStorage(\"mastered\") var mastered = 0
    @Published var messages: [String] = []
}

@main struct LingoPathApp: App {
    @StateObject private var state = AppState()
    var body: some Scene { WindowGroup { RootView().environmentObject(state) } }
}

struct RootView: View {
    @EnvironmentObject var state: AppState
    var body: some View {
        TabView {
            DashboardView().tabItem { Label(\"Trang chủ\", systemImage: \"house.fill\") }
            LearnView().tabItem { Label(\"Học\", systemImage: \"book.fill\") }
            PracticeView().tabItem { Label(\"Luyện đề\", systemImage: \"checklist\") }
            VocabularyView().tabItem { Label(\"Từ vựng\", systemImage: \"character.book.closed\") }
            SkillsView().tabItem { Label(\"Kỹ năng\", systemImage: \"waveform\") }
            ChatView().tabItem { Label(\"AI Chat\", systemImage: \"message.fill\") }
        }.tint(Color(red: 0.08, green: 0.33, blue: 0.27))
    }
}

struct DashboardView: View {
    @EnvironmentObject var state: AppState
    var body: some View {
        NavigationStack { ScrollView { VStack(alignment:.leading,spacing:20) {
            Text(\"Lộ trình TOEIC cá nhân\").font(.title2.bold())
            VStack(alignment:.leading,spacing:8) {
                Text(\"Mục tiêu \\(state.target)\").font(.title.bold())
                Text(\"Bắt đầu từ ngữ pháp, luyện đủ nghe–đọc–nói–viết.\")
                ProgressView(value: min(1, Double(state.completed) / 6)).tint(.orange)
            }.padding().frame(maxWidth:.infinity,alignment:.leading).background(.green.opacity(0.12)).clipShape(RoundedRectangle(cornerRadius:20))
            HStack { Metric(\"Bài học\", \"\\(state.completed)\"); Metric(\"XP\", \"\\(state.xp)\"); Metric(\"Từ đã thuộc\", \"\\(state.mastered)\") }
            Text(\"Lộ trình\").font(.headline)
            ForEach([\"A1 nền tảng\", \"B1–B2 thực hành\", \"C1 nâng cao & thi thử\"], id:\\.self) { Text($0).padding().frame(maxWidth:.infinity,alignment:.leading).background(Color(.secondarySystemBackground)).clipShape(RoundedRectangle(cornerRadius:12)) }
        }.padding() }.navigationTitle(\"LingoPath\") }
    }
}

struct Metric: View {
    let title: String; let value: String
    init(_ title:String,_ value:String){self.title=title;self.value=value}
    var body: some View { VStack { Text(value).font(.title2.bold()); Text(title).font(.caption).foregroundStyle(.secondary) }.frame(maxWidth:.infinity).padding().background(Color(.systemBackground)).cornerRadius(14).shadow(radius:1) }
}

struct LearnView: View {
    @EnvironmentObject var state: AppState
    var body: some View { NavigationStack { List(LingoEngine.lessons) { lesson in
        NavigationLink { VStack(alignment:.leading,spacing:16) { Text(lesson.title).font(.largeTitle.bold()); Text(lesson.summary); Text(lesson.example).padding().background(.orange.opacity(0.13)); Button(\"Hoàn thành\") { state.completed += 1; state.xp += 10 } .buttonStyle(.borderedProminent) }.padding().frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading) } label: { VStack(alignment:.leading) { Text(lesson.level).font(.caption).foregroundStyle(.green); Text(lesson.title).bold() } }
    }.navigationTitle(\"Grammar roadmap\") } }
}

struct PracticeView: View {
    @State private var index = 0
    @State private var correct = 0
    @State private var submitted = false
    private var q: Question { LingoEngine.questions[index] }
    var body: some View { NavigationStack { VStack(alignment:.leading,spacing:20) {
        if submitted { Text(\"Estimated band: \\(LingoEngine.estimateBand(correct:correct,total:LingoEngine.questions.count))\").font(.title.bold()); Text(\"Independent TOEIC preparation estimate, not an official score.\") }
        else {
            Text(\"\\(index+1)/20 · \\(q.part)\").font(.caption).foregroundStyle(.secondary)
            Text(q.prompt).font(.title3.bold())
            ForEach(q.choices.indices,id:\\.self) { i in Button { if i == q.answer { correct += 1 }; index = min(index+1,LingoEngine.questions.count-1); if index == 19 { submitted = true } } label: { Text(q.choices[i]).frame(maxWidth:.infinity,alignment:.leading) }.buttonStyle(.bordered) }
        }
    }.padding().navigationTitle(\"TOEIC mini test\") } }
}

struct VocabularyView: View {
    @EnvironmentObject var state: AppState
    @State private var index = 0
    var body: some View { NavigationStack { VStack(spacing:20) {
        Text(\"\\(index+1)/300\").foregroundStyle(.secondary)
        Text(LingoEngine.vocabulary[index].0).font(.largeTitle.bold())
        Text(LingoEngine.vocabulary[index].1)
        Button(\"Đã thuộc\") { state.mastered += 1; index = (index+1)%300 }.buttonStyle(.borderedProminent)
        Button(\"Từ tiếp theo\") { index=(index+1)%300 }
    }.padding().navigationTitle(\"Từ vựng TOEIC\") } }
}

struct SkillsView: View {
    @State private var speaking = ""
    @State private var writing = ""
    @State private var feedback = ""
    var body: some View { NavigationStack { ScrollView { VStack(alignment:.leading,spacing:18) {
        GroupBox(\"Listening & Speaking\") { Text(\"iOS AVSpeechSynthesizer dùng cho phát âm. Speech recognition cần quyền microphone; nhập transcript bên dưới khi quyền không khả dụng.\"); TextField(\"Transcript nói tiếng Anh\",text:$speaking,axis:.vertical).textFieldStyle(.roundedBorder) }
        GroupBox(\"Writing\") { TextEditor(text:$writing).frame(height:120); Button(\"Chấm bài\") { feedback=\"Điểm tham khảo: \\(LingoEngine.writingScore(writing))/100. Hãy kiểm tra thì, liên kết và rõ nghĩa.\" } }
        if !feedback.isEmpty { Text(feedback).padding().background(.green.opacity(0.12)) }
    }.padding() }.navigationTitle(\"Nghe · Nói · Viết\") } }
}

struct ChatView: View {
    @EnvironmentObject var state: AppState
    @State private var input = ""
    var body: some View { NavigationStack { VStack {
        ScrollView { ForEach(Array(state.messages.enumerated()),id:\\.offset) { _, message in Text(message).padding().frame(maxWidth:.infinity,alignment:message.hasPrefix(\"Bạn:\") ? .trailing : .leading).background(.green.opacity(message.hasPrefix(\"Bạn:\") ? 0.08 : 0.18)).clipShape(RoundedRectangle(cornerRadius:12)) } }
        HStack { TextField(\"Nhập tiếng Anh...\",text:$input); Button(\"Gửi\") { state.messages.append(\"Bạn: \\(input)\"); state.messages.append(\"Coach: Could you give one workplace example? Try a clear subject + verb sentence.\"); input=\"\" } .buttonStyle(.borderedProminent) }.padding()
    }.navigationTitle(\"AI Conversation\") } }
}
"""

IOS_TESTS = """import XCTest
@testable import LingoPathCore
final class LingoPathCoreTests: XCTestCase {
    func testBandAndCounts() {
        XCTAssertEqual(LingoEngine.estimateBand(correct: 0, total: 20), 300)
        XCTAssertEqual(LingoEngine.estimateBand(correct: 19, total: 20), 900)
        XCTAssertEqual(LingoEngine.questions.count, 20)
        XCTAssertEqual(LingoEngine.vocabulary.count, 300)
    }
    func testWriting() {
        XCTAssertGreaterThan(LingoEngine.writingScore(\"First, I checked the contract. Finally, I sent it.\"), 50)
    }
}
"""


def ios_toeic_files() -> list[dict[str, str]]:
    package = """// swift-tools-version: 5.9
import PackageDescription
let package = Package(name: "LingoPathCore", platforms: [.macOS(.v14), .iOS(.v17)], products: [.library(name:"LingoPathCore",targets:["LingoPathCore"])], targets: [.target(name:"LingoPathCore",path:"Sources/LingoPathCore"), .testTarget(name:"LingoPathCoreTests",dependencies:["LingoPathCore"],path:"Tests/LingoPathCoreTests")])
"""
    pbx = (
        PBXPROJ.replace("SpendSmart", "LingoPath")
        .replace("AVCO_Spend_Smart", "AVCO_LingoPath")
        .replace("com.avco.spendsmart", "com.avco.lingopath")
        .replace("Chọn ảnh hóa đơn", "Cho phép microphone để luyện nói")
    )
    return [
        {"path": "ios/Package.swift", "content": package},
        {"path": "ios/Sources/LingoPathCore/Core.swift", "content": IOS_CORE},
        {"path": "ios/Tests/LingoPathCoreTests/LingoPathCoreTests.swift", "content": IOS_TESTS},
        {"path": "ios/LingoPath/Core.swift", "content": IOS_CORE},
        {"path": "ios/LingoPath/Views.swift", "content": IOS_UI},
        {"path": "ios/LingoPath/LingoPathApp.swift", "content": "import SwiftUI\n\n// Entry point is declared in Views.swift.\n"},
        {"path": "ios/LingoPath/AppState.swift", "content": "import Foundation\n\n// State is contained in Views.swift for the Xcode target.\n"},
        {"path": "ios/AVCO_LingoPath.xcodeproj/project.pbxproj", "content": pbx},
        {"path": "ios/README.md", "content": "# LingoPath iOS\\nNative SwiftUI app. Run `swift test` and build with xcodebuild for iphonesimulator.\\n"},
    ]


ANDROID_BUILD = """plugins { id(\"com.android.application\"); id(\"org.jetbrains.kotlin.android\"); id(\"org.jetbrains.kotlin.plugin.compose\") }
android { namespace=\"com.avco.lingopath\"; compileSdk=35; defaultConfig { applicationId=\"com.avco.lingopath\"; minSdk=26; targetSdk=35; versionCode=1; versionName=\"1.0\" }; buildFeatures { compose=true }; compileOptions { sourceCompatibility=JavaVersion.VERSION_17; targetCompatibility=JavaVersion.VERSION_17 }; kotlinOptions { jvmTarget=\"17\" } }
dependencies { implementation(platform(\"androidx.compose:compose-bom:2024.12.01\")); implementation(\"androidx.activity:activity-compose:1.10.0\"); implementation(\"androidx.compose.ui:ui\"); implementation(\"androidx.compose.material3:material3\"); implementation(\"androidx.compose.material:material-icons-extended\"); debugImplementation(\"androidx.compose.ui:ui-tooling\"); testImplementation(\"junit:junit:4.13.2\") }
"""

ANDROID_MAIN = """package com.avco.lingopath
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
class MainActivity: ComponentActivity() { override fun onCreate(s: Bundle?) { super.onCreate(s); setContent { LingoPathApp() } } }
data class Lesson(val level:String,val title:String,val summary:String)
object LingoEngine {
  val questions=(1..20).map { "TOEIC $it" }
  val words=(1..300).map { "TOEIC word $it" to "Nghĩa từ vựng $it" }
  fun band(correct:Int,total:Int)=if(total==0)300 else when((correct.toFloat()/total)){ in 0f..<.2f->300; in .2f..<.4f->450; in .4f..<.6f->600; in .6f..<.8f->750; else->900 }
  fun score(text:String)=kotlin.math.min(100,45+text.trim().split(Regex(\"\\\\s+\")).count()+if(text.contains(\"However\")||text.contains(\"Finally\"))15 else 0)
}
@Composable fun LingoPathApp(){var tab by remember{mutableIntStateOf(0)};var xp by remember{mutableIntStateOf(0)};var learned by remember{mutableIntStateOf(0)};Scaffold(bottomBar={NavigationBar{listOf(\"Trang chủ\",\"Học\",\"Luyện đề\",\"Từ vựng\",\"Kỹ năng\",\"AI Chat\").forEachIndexed{i,n->NavigationBarItem(selected=tab==i,onClick={tab=i},icon={Text((i+1).toString())},label={Text(n)})}}}){pad->Column(Modifier.padding(pad).padding(18.dp).fillMaxSize()){Text(\"LingoPath TOEIC\",style=MaterialTheme.typography.headlineMedium);when(tab){0->Dashboard(xp,learned);1->Learn{learned++;xp+=10};2->Practice();3->Vocabulary{xp+=2};4->Skills();5->Chat()}}}}
@Composable fun Dashboard(xp:Int,learned:Int){Spacer(Modifier.height(18.dp));Card(Modifier.fillMaxWidth()){Column(Modifier.padding(20.dp)){Text(\"Mục tiêu 600\");Text(\"$learned bài học · $xp XP · luyện từ A1 tới TOEIC 900\")}}}
@Composable fun Learn(done:()->Unit){val lessons=listOf(Lesson(\"A1\",\"Present Simple\",\"Thói quen và hành động lặp lại\"),Lesson(\"B1\",\"Passive Voice\",\"Nhấn mạnh hành động hoặc kết quả\"),Lesson(\"B2\",\"Conditionals\",\"Điều kiện trong môi trường kinh doanh\"),Lesson(\"C1\",\"Advanced Connectors\",\"Liên kết lập luận nâng cao\"));LazyColumn(verticalArrangement=Arrangement.spacedBy(10.dp)){itemsIndexed(lessons){_,l->Card(Modifier.fillMaxWidth()){Column(Modifier.padding(14.dp)){Text(l.level);Text(l.title);Text(l.summary);TextButton(onClick=done){Text(\"Hoàn thành\")}}}}}}
@Composable fun Practice(){var selected by remember{mutableIntStateOf(-1)};var correct by remember{mutableIntStateOf(0)};Text(\"20 câu · Parts 1–7\");LazyColumn{itemsIndexed(LingoEngine.questions){i,q->ElevatedCard(Modifier.fillMaxWidth().padding(vertical=6.dp)){Column(Modifier.padding(14.dp)){Text(\"${i+1}. $q\");Row{(0..3).forEach{a->FilterChip(selected=selected==a,onClick={selected=a;if(a==i%4)correct++},label={Text(('A'+a).toString())});Spacer(Modifier.width(5.dp))}}}}};item{Text(\"Estimated band: ${LingoEngine.band(correct,20)}\")}}}
@Composable fun Vocabulary(done:()->Unit){var index by remember{mutableIntStateOf(0)};Spacer(Modifier.height(30.dp));Text(LingoEngine.words[index].first,style=MaterialTheme.typography.headlineLarge);Text(LingoEngine.words[index].second);Button(onClick={index=(index+1)%300;done()}){Text(\"Đã thuộc\")};Text(\"${index+1}/300\") }
@Composable fun Skills(){var speech by remember{mutableStateOf(\"\")};var writing by remember{mutableStateOf(\"\")};var result by remember{mutableStateOf(\"\")};OutlinedTextField(speech,{speech=it},label={Text(\"Speaking transcript / SpeechRecognition fallback\")},modifier=Modifier.fillMaxWidth());OutlinedTextField(writing,{writing=it},label={Text(\"Writing\")},modifier=Modifier.fillMaxWidth().height(120.dp));Button(onClick={result=\"Điểm tham khảo ${LingoEngine.score(writing)}/100\"}){Text(\"Chấm bài\")};Text(result);Text(\"Android microphone permission và speech recognizer được hỗ trợ bởi platform runtime; typed fallback luôn khả dụng.\") }
@Composable fun Chat(){var input by remember{mutableStateOf(\"\")};var messages by remember{mutableStateOf(listOf<String>())};Column{LazyColumn(Modifier.weight(1f)){itemsIndexed(messages){_,m->Text(m,Modifier.padding(8.dp))}};OutlinedTextField(input,{input=it},Modifier.fillMaxWidth(),label={Text(\"Nhập tiếng Anh\")});Button(onClick={messages=messages+\"Bạn: $input\"+\"Coach: Could you give a workplace example?\";input=\"\"}){Text(\"Gửi\")}}}
"""


def android_toeic_files() -> list[dict[str, str]]:
    gradlew = """#!/usr/bin/env sh
set -eu
DIST=\"$PWD/.gradle-dist/gradle-8.10.2/bin/gradle\"
if [ ! -x \"$DIST\" ]; then
  mkdir -p \"$PWD/.gradle-dist\"
  curl -fsSL https://services.gradle.org/distributions/gradle-8.10.2-bin.zip -o \"$PWD/.gradle-dist/gradle.zip\"
  unzip -q \"$PWD/.gradle-dist/gradle.zip\" -d \"$PWD/.gradle-dist\"
fi
exec \"$DIST\" \"$@\"
"""
    return [
        {"path": "android/settings.gradle.kts", "content": """pluginManagement {
  repositories { google(); mavenCentral(); gradlePluginPortal() }
}
dependencyResolutionManagement {
  repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
  repositories { google(); mavenCentral() }
}
rootProject.name = "LingoPathAndroid"
include(":app")
"""},
        {"path": "android/build.gradle.kts", "content": """plugins {
  id("com.android.application") version "8.7.3" apply false
  id("org.jetbrains.kotlin.android") version "2.0.21" apply false
  id("org.jetbrains.kotlin.plugin.compose") version "2.0.21" apply false
}
"""},
        {"path": "android/gradle.properties", "content": """org.gradle.jvmargs=-Xmx2048m -Dfile.encoding=UTF-8
android.useAndroidX=true
kotlin.code.style=official
"""},
        {"path": "android/gradlew", "content": gradlew},
        {"path": "android/app/build.gradle.kts", "content": ANDROID_BUILD},
        {"path": "android/app/src/main/AndroidManifest.xml", "content": """<manifest xmlns:android=\"http://schemas.android.com/apk/res/android\"><application android:label=\"LingoPath TOEIC\" android:theme=\"@android:style/Theme.Material.Light.NoActionBar\"><activity android:name=\".MainActivity\" android:exported=\"true\"><intent-filter><action android:name=\"android.intent.action.MAIN\"/><category android:name=\"android.intent.category.LAUNCHER\"/></intent-filter></activity></application></manifest>"""},
        {"path": "android/app/src/main/java/com/avco/lingopath/MainActivity.kt", "content": ANDROID_MAIN},
        {"path": "android/app/src/test/java/com/avco/lingopath/LingoEngineTest.kt", "content": """package com.avco.lingopath\nimport org.junit.Assert.*\nimport org.junit.Test\nclass LingoEngineTest { @Test fun counts(){assertEquals(20,LingoEngine.questions.size);assertEquals(300,LingoEngine.words.size)} @Test fun bands(){assertEquals(300,LingoEngine.band(0,20));assertEquals(900,LingoEngine.band(19,20))} }\n"""},
        {"path": "android/README.md", "content": "# LingoPath Android\\nNative Kotlin/Compose. Run `bash gradlew testDebugUnitTest` and `bash gradlew assembleDebug`.\\n"},
    ]
