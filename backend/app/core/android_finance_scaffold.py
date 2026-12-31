from __future__ import annotations


SETTINGS = """pluginManagement {
  repositories { google(); mavenCentral(); gradlePluginPortal() }
}
dependencyResolutionManagement {
  repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
  repositories { google(); mavenCentral() }
}
rootProject.name = "SpendSmartAndroid"
include(":app")
"""

ROOT_BUILD = """plugins {
    id("com.android.application") version "8.7.3" apply false
    id("org.jetbrains.kotlin.android") version "2.0.21" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.0.21" apply false
}
"""

PROPERTIES = """org.gradle.jvmargs=-Xmx2048m -Dfile.encoding=UTF-8
android.useAndroidX=true
kotlin.code.style=official
android.nonTransitiveRClass=true
"""

APP_BUILD = """plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "com.avco.spendsmart"
    compileSdk = 35
    defaultConfig {
        applicationId = "com.avco.spendsmart"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { compose = true }
    testOptions { unitTests.isReturnDefaultValues = true }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.12.01"))
    implementation("androidx.activity:activity-compose:1.10.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("io.coil-kt:coil-compose:2.7.0")
    implementation("com.google.code.gson:gson:2.11.0")
    debugImplementation("androidx.compose.ui:ui-tooling")
    testImplementation("junit:junit:4.13.2")
}
"""

ENGINE = """package com.avco.spendsmart

import java.util.UUID
import kotlin.math.max
import kotlin.math.min
import android.content.Context
import com.google.gson.Gson

enum class TransactionType { INCOME, EXPENSE }
data class Category(val id: String = UUID.randomUUID().toString(), val name: String, val icon: String = "")
data class Account(val id: String = UUID.randomUUID().toString(), val name: String, val kind: String, val opening: Long = 0)
data class Transaction(
    val id: String = UUID.randomUUID().toString(),
    val type: TransactionType,
    val amount: Long,
    val categoryId: String,
    val accountId: String,
    val merchant: String = "",
    val note: String = "",
    val date: Long = System.currentTimeMillis(),
    val receiptUri: String? = null,
    val recurringKey: String? = null,
)
data class Budget(val id: String = UUID.randomUUID().toString(), val categoryId: String? = null, val monthlyLimit: Long)
data class Goal(val id: String = UUID.randomUUID().toString(), val name: String, val target: Long, val saved: Long = 0)
data class Recurring(val id: String = UUID.randomUUID().toString(), val transaction: Transaction, val nextDate: Long, val weekly: Boolean = false)
data class AppData(
    val transactions: List<Transaction> = emptyList(),
    val categories: List<Category> = emptyList(),
    val accounts: List<Account> = emptyList(),
    val budgets: List<Budget> = emptyList(),
    val goals: List<Goal> = emptyList(),
)
class FinanceStorage(context: Context) {
    private val preferences = context.getSharedPreferences("spend-smart", Context.MODE_PRIVATE)
    private val gson = Gson()
    fun save(data: AppData) = preferences.edit().putString("snapshot", gson.toJson(data)).apply()
    fun load(): AppData? = runCatching {
        gson.fromJson(preferences.getString("snapshot", null), AppData::class.java)
    }.getOrNull()
}

object FinanceEngine {
    fun balance(transactions: List<Transaction>, accounts: List<Account>): Long =
        accounts.sumOf { it.opening } + transactions.sumOf {
            if (it.type == TransactionType.INCOME) it.amount else -it.amount
        }
    fun expense(transactions: List<Transaction>): Long =
        transactions.filter { it.type == TransactionType.EXPENSE }.sumOf { it.amount }
    fun budgetProgress(spent: Long, limit: Long): Double =
        if (limit <= 0) 0.0 else min(1.5, max(0.0, spent.toDouble() / limit))
    fun budgetAlert(spent: Long, limit: Long): String? =
        when {
            limit <= 0 -> null
            spent > limit -> "Đã vượt hạn mức"
            budgetProgress(spent, limit) >= 0.9 -> "Đạt 90% hạn mức"
            budgetProgress(spent, limit) >= 0.7 -> "Đạt 70% hạn mức"
            else -> null
        }
    fun canDeleteCategory(categoryId: String, transactions: List<Transaction>) =
        transactions.none { it.categoryId == categoryId }
    fun goalProgress(goal: Goal) = if (goal.target <= 0) 0.0 else min(1.0, max(0.0, goal.saved.toDouble() / goal.target))
    fun generateRecurring(items: List<Recurring>, transactions: List<Transaction>, through: Long): List<Transaction> {
        val existing = transactions.mapNotNull { it.recurringKey }.toSet()
        val generated = mutableListOf<Transaction>()
        items.forEach { item ->
            var cursor = item.nextDate
            var guard = 0
            while (cursor <= through && guard < 120) {
                val key = "${item.id}-$cursor"
                if (key !in existing) generated += item.transaction.copy(
                    id = UUID.randomUUID().toString(),
                    date = cursor,
                    recurringKey = key,
                )
                cursor += if (item.weekly) 7L * 86_400_000 else 30L * 86_400_000
                guard++
            }
        }
        return generated
    }
}
"""

MAIN = """package com.avco.spendsmart

import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import java.text.NumberFormat
import java.util.Locale

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { SpendSmartTheme { SpendSmartApp() } }
    }
}

@Composable fun SpendSmartTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = lightColorScheme(primary = Color(0xFF2563EB)), content = content)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable fun SpendSmartApp() {
    val context = LocalContext.current
    val storage = remember { FinanceStorage(context) }
    val food = Category(name = "Ăn uống", icon = "food")
    val travel = Category(name = "Đi lại", icon = "travel")
    val home = Category(name = "Nhà ở", icon = "home")
    val income = Category(name = "Lương", icon = "income")
    val categories = remember { mutableStateListOf(food, travel, home, income) }
    val accounts = remember { mutableStateListOf(Account(name = "Tiền mặt", kind = "cash", opening = 2_000_000), Account(name = "Ngân hàng", kind = "bank", opening = 12_000_000)) }
    val transactions = remember { mutableStateListOf(
        Transaction(type = TransactionType.INCOME, amount = 18_000_000, categoryId = income.id, accountId = accounts[1].id, merchant = "Công ty"),
        Transaction(type = TransactionType.EXPENSE, amount = 850_000, categoryId = food.id, accountId = accounts[0].id, merchant = "Siêu thị"),
        Transaction(type = TransactionType.EXPENSE, amount = 420_000, categoryId = travel.id, accountId = accounts[0].id, merchant = "Grab"),
        Transaction(type = TransactionType.EXPENSE, amount = 3_200_000, categoryId = home.id, accountId = accounts[1].id, merchant = "Chủ nhà"),
    ) }
    val budgets = remember { mutableStateListOf(Budget(categoryId = food.id, monthlyLimit = 5_000_000), Budget(categoryId = travel.id, monthlyLimit = 2_000_000), Budget(monthlyLimit = 12_000_000)) }
    val goals = remember { mutableStateListOf(Goal(name = "Quỹ khẩn cấp", target = 30_000_000, saved = 9_000_000)) }
    var initialized by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) {
        storage.load()?.let { saved ->
            categories.clear(); categories.addAll(saved.categories)
            accounts.clear(); accounts.addAll(saved.accounts)
            transactions.clear(); transactions.addAll(saved.transactions)
            budgets.clear(); budgets.addAll(saved.budgets)
            goals.clear(); goals.addAll(saved.goals)
        }
        initialized = true
    }
    LaunchedEffect(initialized, transactions.size, categories.size, accounts.size, budgets.size, goals.size) {
        if (initialized) storage.save(AppData(transactions, categories, accounts, budgets, goals))
    }
    var tab by remember { mutableIntStateOf(0) }
    var showAdd by remember { mutableStateOf(false) }
    var onboarded by rememberSaveable { mutableStateOf(false) }
    if (!onboarded) {
        Onboarding { onboarded = true }
        return
    }
    Scaffold(
        topBar = { CenterAlignedTopAppBar(title = { Text("AVCO Spend Smart") }) },
        floatingActionButton = { if (tab == 0 || tab == 1) FloatingActionButton(onClick = { showAdd = true }) { Icon(Icons.Default.Add, "Thêm giao dịch") } },
        bottomBar = {
            NavigationBar {
                listOf(Icons.Default.BarChart, Icons.Default.ReceiptLong, Icons.Default.Speed, Icons.Default.Flag, Icons.Default.Settings)
                    .forEachIndexed { index, icon ->
                        NavigationBarItem(
                            selected = tab == index,
                            onClick = { tab = index },
                            icon = { Icon(icon, listOf("Tổng quan","Giao dịch","Ngân sách","Mục tiêu","Cài đặt")[index]) },
                            label = { Text(listOf("Tổng quan","Giao dịch","Ngân sách","Mục tiêu","Cài đặt")[index]) },
                        )
                    }
            }
        }
    ) { padding ->
        Box(Modifier.padding(padding)) {
            when (tab) {
                0 -> Overview(transactions, accounts, budgets, categories)
                1 -> Transactions(transactions, categories)
                2 -> Budgets(budgets, transactions, categories)
                3 -> Goals(goals)
                4 -> SettingsScreen(categories, accounts, transactions)
            }
        }
        if (showAdd) AddTransactionDialog(categories, accounts, onDismiss = { showAdd = false }) { transactions += it; showAdd = false }
    }
}

fun vnd(value: Number) = NumberFormat.getCurrencyInstance(Locale("vi","VN")).format(value.toLong())

@Composable fun Onboarding(onDone: () -> Unit) {
    var name by remember { mutableStateOf("") }
    Column(
        Modifier.fillMaxSize().padding(28.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Icon(Icons.Default.AccountBalanceWallet, null, tint = Color(0xFF2563EB), modifier = Modifier.size(72.dp))
        Spacer(Modifier.height(18.dp))
        Text("AVCO Spend Smart", style = MaterialTheme.typography.headlineLarge, fontWeight = FontWeight.Bold)
        Text("Quản lý chi tiêu local, rõ ràng và riêng tư.", color = Color.Gray)
        Spacer(Modifier.height(20.dp))
        OutlinedTextField(name, { name = it }, label = { Text("Tên hiển thị") }, modifier = Modifier.fillMaxWidth())
        Spacer(Modifier.height(12.dp))
        Button(onClick = onDone, modifier = Modifier.fillMaxWidth()) { Text("Bắt đầu dùng DEMO") }
        Spacer(Modifier.height(10.dp))
        Text("Dữ liệu DEMO chỉ lưu trên thiết bị; không OCR hoặc kết nối tài khoản thật.", color = Color.Gray)
    }
}

@Composable fun Overview(transactions: List<Transaction>, accounts: List<Account>, budgets: List<Budget>, categories: List<Category>) {
    val totalExpense = FinanceEngine.expense(transactions)
    val income = transactions.filter { it.type == TransactionType.INCOME }.sumOf { it.amount }
    val balance = FinanceEngine.balance(transactions, accounts)
    LazyColumn(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Card(colors = CardDefaults.cardColors(containerColor = Color(0xFF2563EB))) {
                Column(Modifier.padding(20.dp)) {
                    Text("Số dư hiện tại", color = Color.White.copy(alpha = .8f))
                    Text(vnd(balance), style = MaterialTheme.typography.headlineMedium, color = Color.White, fontWeight = FontWeight.Bold)
                    Text("Thu ${vnd(income)} · Chi ${vnd(totalExpense)}", color = Color.White.copy(alpha = .85f))
                }
            }
        }
        items(budgets) { budget ->
            BudgetCard(budget, transactions, categories)
        }
        item { Text("Gần đây", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold) }
        items(transactions.take(6)) { TransactionRow(it, categories) }
    }
}

@Composable fun TransactionRow(item: Transaction, categories: List<Category>) {
    val category = categories.firstOrNull { it.id == item.categoryId }?.name ?: "Khác"
    ListItem(
        headlineContent = { Text(item.merchant.ifBlank { category }) },
        supportingContent = { Text(category) },
        trailingContent = { Text((if (item.type == TransactionType.EXPENSE) "-" else "+") + vnd(item.amount), color = if (item.type == TransactionType.EXPENSE) Color.Black else Color(0xFF15803D)) }
    )
}

@Composable fun Transactions(transactions: List<Transaction>, categories: List<Category>) {
    var query by remember { mutableStateOf("") }
    LazyColumn(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { OutlinedTextField(value = query, onValueChange = { query = it }, label = { Text("Tìm merchant, ghi chú, danh mục") }, modifier = Modifier.fillMaxWidth()) }
        items(transactions.filter { query.isBlank() || it.merchant.contains(query, true) || it.note.contains(query, true) }) { TransactionRow(it, categories) }
    }
}

@Composable fun BudgetCard(budget: Budget, transactions: List<Transaction>, categories: List<Category>) {
    val spent = transactions.filter { it.type == TransactionType.EXPENSE && (budget.categoryId == null || it.categoryId == budget.categoryId) }.sumOf { it.amount }
    val progress = FinanceEngine.budgetProgress(spent, budget.monthlyLimit)
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp)) {
            Text(budget.categoryId?.let { id -> categories.firstOrNull { it.id == id }?.name } ?: "Tổng chi tiêu", fontWeight = FontWeight.SemiBold)
            Text("${vnd(spent)} / ${vnd(budget.monthlyLimit)}")
            LinearProgressIndicator(progress = { progress.toFloat().coerceIn(0f, 1f) }, modifier = Modifier.fillMaxWidth().padding(top = 8.dp), color = if (progress > 1) Color.Red else Color(0xFF2563EB))
            FinanceEngine.budgetAlert(spent, budget.monthlyLimit)?.let { Text(it, color = if (progress > 1) Color.Red else Color(0xFFB45309)) }
        }
    }
}

@Composable fun Budgets(budgets: List<Budget>, transactions: List<Transaction>, categories: List<Category>) {
    LazyColumn(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        items(budgets) { BudgetCard(it, transactions, categories) }
        item { Text("Cảnh báo tại 70%, 90%, 100% và khi vượt ngân sách. Local-only.") }
    }
}

@Composable fun Goals(goals: MutableList<Goal>) {
    LazyColumn(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        items(goals) { goal ->
            Card {
                Column(Modifier.padding(16.dp)) {
                    Text(goal.name, style = MaterialTheme.typography.titleMedium)
                    LinearProgressIndicator(progress = { FinanceEngine.goalProgress(goal).toFloat() }, modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp))
                    Text("${vnd(goal.saved)} / ${vnd(goal.target)}")
                    TextButton(onClick = {
                        val index = goals.indexOf(goal); goals[index] = goal.copy(saved = goal.saved + 100_000)
                    }) { Text("Đóng góp 100.000 VND") }
                }
            }
        }
    }
}

@Composable fun SettingsScreen(categories: MutableList<Category>, accounts: MutableList<Account>, transactions: List<Transaction>) {
    var newCategory by remember { mutableStateOf("") }
    LazyColumn(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Text("Cài đặt và dữ liệu local", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold) }
        item { OutlinedTextField(newCategory, { newCategory = it }, label = { Text("Danh mục mới") }, trailingIcon = { IconButton(onClick = { if (newCategory.isNotBlank()) { categories += Category(name = newCategory); newCategory = "" } }) { Icon(Icons.Default.Add, "Thêm") } }) }
        items(categories) { category -> ListItem(headlineContent = { Text(category.name) }, trailingContent = { TextButton(onClick = { if (FinanceEngine.canDeleteCategory(category.id, transactions)) categories -= category }, enabled = FinanceEngine.canDeleteCategory(category.id, transactions)) { Text("Xóa") } }) }
        items(accounts) { account -> ListItem(headlineContent = { Text(account.name) }, supportingContent = { Text("${account.kind} · ${vnd(account.opening)}") }) }
        item { Text("Lưu local, không telemetry/backend. OCR chưa được kích hoạt; ảnh hóa đơn chỉ được lưu và nhập thủ công.", color = Color.Gray) }
    }
}

@Composable fun AddTransactionDialog(categories: List<Category>, accounts: List<Account>, onDismiss: () -> Unit, onAdd: (Transaction) -> Unit) {
    var amount by remember { mutableStateOf("") }
    var merchant by remember { mutableStateOf("") }
    var note by remember { mutableStateOf("") }
    var type by remember { mutableStateOf(TransactionType.EXPENSE) }
    var categoryIndex by remember { mutableIntStateOf(0) }
    var accountIndex by remember { mutableIntStateOf(0) }
    var receiptUri by remember { mutableStateOf<Uri?>(null) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { receiptUri = it }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Giao dịch mới") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                SingleChoiceSegmentedButtonRow {
                    SegmentedButton(selected = type == TransactionType.EXPENSE, onClick = { type = TransactionType.EXPENSE }, shape = SegmentedButtonDefaults.itemShape(0, 2)) { Text("Chi") }
                    SegmentedButton(selected = type == TransactionType.INCOME, onClick = { type = TransactionType.INCOME }, shape = SegmentedButtonDefaults.itemShape(1, 2)) { Text("Thu") }
                }
                OutlinedTextField(amount, { amount = it.filter(Char::isDigit) }, label = { Text("Số tiền VND") })
                OutlinedTextField(merchant, { merchant = it }, label = { Text("Đơn vị/merchant") })
                OutlinedTextField(note, { note = it }, label = { Text("Ghi chú") })
                Text("Danh mục: ${categories.getOrNull(categoryIndex)?.name ?: ""}")
                Row { IconButton(onClick = { categoryIndex = (categoryIndex - 1 + categories.size) % categories.size }) { Icon(Icons.Default.ChevronLeft, null) }; IconButton(onClick = { categoryIndex = (categoryIndex + 1) % categories.size }) { Icon(Icons.Default.ChevronRight, null) } }
                Text("Tài khoản: ${accounts.getOrNull(accountIndex)?.name ?: ""}")
                TextButton(onClick = { picker.launch("image/*") }) { Icon(Icons.Default.CameraAlt, null); Text("Chọn/chụp hóa đơn (chưa OCR)") }
                receiptUri?.let { AsyncImage(model = it, contentDescription = "Ảnh hóa đơn", modifier = Modifier.height(100.dp)) }
            }
        },
        confirmButton = {
            TextButton(onClick = {
                val value = amount.toLongOrNull() ?: 0
                if (value > 0 && categories.isNotEmpty() && accounts.isNotEmpty()) onAdd(Transaction(type = type, amount = value, categoryId = categories[categoryIndex].id, accountId = accounts[accountIndex].id, merchant = merchant, note = note, receiptUri = receiptUri?.toString()))
            }, enabled = (amount.toLongOrNull() ?: 0) > 0) { Text("Lưu") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Hủy") } }
    )
}
"""

TEST = """package com.avco.spendsmart

import org.junit.Assert.*
import org.junit.Test

class FinanceEngineTest {
    @Test fun balanceAndBudget() {
        val account = Account(name = "Cash", kind = "cash", opening = 5_000_000)
        val category = Category(name = "Food")
        val rows = listOf(
            Transaction(type = TransactionType.INCOME, amount = 2_000_000, categoryId = category.id, accountId = account.id),
            Transaction(type = TransactionType.EXPENSE, amount = 700_000, categoryId = category.id, accountId = account.id),
        )
        assertEquals(6_300_000, FinanceEngine.balance(rows, listOf(account)))
        assertEquals("Đạt 70% hạn mức", FinanceEngine.budgetAlert(700_000, 1_000_000))
        assertEquals("Đã vượt hạn mức", FinanceEngine.budgetAlert(1_100_000, 1_000_000))
    }
    @Test fun categoryDeletionAndGoalProgress() {
        val category = Category(name = "Travel")
        val tx = Transaction(type = TransactionType.EXPENSE, amount = 1, categoryId = category.id, accountId = "cash")
        assertFalse(FinanceEngine.canDeleteCategory(category.id, listOf(tx)))
        assertEquals(1.0, FinanceEngine.goalProgress(Goal(name = "Reserve", target = 100, saved = 120)), 0.001)
    }
    @Test fun recurringIsIdempotent() {
        val category = Category(name = "Rent")
        val recurring = Recurring(transaction = Transaction(type = TransactionType.EXPENSE, amount = 1000, categoryId = category.id, accountId = "cash"), nextDate = 1)
        assertEquals(1, FinanceEngine.generateRecurring(listOf(recurring), emptyList(), 1).size)
        val generated = FinanceEngine.generateRecurring(listOf(recurring), emptyList(), 1)
        assertTrue(FinanceEngine.generateRecurring(listOf(recurring), generated, 1).isEmpty())
    }
}
"""

MANIFEST = """<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <uses-permission android:name="android.permission.CAMERA"/>
    <application android:allowBackup="true" android:label="AVCO Spend Smart">
        <activity android:name=".MainActivity" android:exported="true">
            <intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter>
        </activity>
    </application>
</manifest>
"""

README = """# AVCO Spend Smart Android

Native Android Kotlin + Jetpack Compose application.

## Build
```bash
./gradlew testDebugUnitTest
./gradlew assembleDebug
```

APK output: `app/build/outputs/apk/debug/app-debug.apk`.

Features: dashboard, transaction management, category/account data, budgets,
limits, goals, receipt image selection, local-only demo data, recurring engine,
settings and mock personal finance workflows. OCR and real cloud/payment
integration are explicitly not included.
"""


def android_finance_files() -> list[dict[str, str]]:
    return [
        {"path": "android/settings.gradle.kts", "content": SETTINGS},
        {"path": "android/build.gradle.kts", "content": ROOT_BUILD},
        {"path": "android/gradle.properties", "content": PROPERTIES},
        {"path": "android/app/build.gradle.kts", "content": APP_BUILD},
        {"path": "android/app/src/main/AndroidManifest.xml", "content": MANIFEST},
        {"path": "android/app/src/main/java/com/avco/spendsmart/FinanceEngine.kt", "content": ENGINE},
        {"path": "android/app/src/main/java/com/avco/spendsmart/MainActivity.kt", "content": MAIN},
        {"path": "android/app/src/test/java/com/avco/spendsmart/FinanceEngineTest.kt", "content": TEST},
        {"path": "android/README.md", "content": README},
    ]
