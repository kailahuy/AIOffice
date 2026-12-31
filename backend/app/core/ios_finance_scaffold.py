from __future__ import annotations

import json


PACKAGE = """// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "SpendSmartCore",
    platforms: [.macOS(.v14), .iOS(.v17)],
    products: [.library(name: "SpendSmartCore", targets: ["SpendSmartCore"])],
    targets: [
        .target(name: "SpendSmartCore", path: "Sources/SpendSmartCore"),
        .testTarget(name: "SpendSmartCoreTests", dependencies: ["SpendSmartCore"], path: "Tests/SpendSmartCoreTests")
    ]
)
"""

CORE = """import Foundation

public enum TransactionType: String, Codable, CaseIterable, Hashable {
    case income, expense
}

public struct Category: Identifiable, Codable, Hashable {
    public var id: UUID
    public var name: String
    public var symbol: String
    public var color: String
    public init(id: UUID = UUID(), name: String, symbol: String, color: String = "#4F7DF3") {
        self.id = id; self.name = name; self.symbol = symbol; self.color = color
    }
}

public struct Account: Identifiable, Codable, Hashable {
    public var id: UUID
    public var name: String
    public var kind: String
    public var openingBalance: Int
    public init(id: UUID = UUID(), name: String, kind: String, openingBalance: Int = 0) {
        self.id = id; self.name = name; self.kind = kind; self.openingBalance = openingBalance
    }
}

public struct Transaction: Identifiable, Codable, Hashable {
    public var id: UUID
    public var type: TransactionType
    public var amount: Int
    public var date: Date
    public var categoryID: UUID
    public var accountID: UUID
    public var merchant: String
    public var note: String
    public var receiptPath: String?
    public var recurringKey: String?
    public init(id: UUID = UUID(), type: TransactionType, amount: Int, date: Date = Date(), categoryID: UUID, accountID: UUID, merchant: String = "", note: String = "", receiptPath: String? = nil, recurringKey: String? = nil) {
        self.id = id; self.type = type; self.amount = amount; self.date = date
        self.categoryID = categoryID; self.accountID = accountID
        self.merchant = merchant; self.note = note; self.receiptPath = receiptPath
        self.recurringKey = recurringKey
    }
}

public struct Budget: Identifiable, Codable, Hashable {
    public var id: UUID
    public var categoryID: UUID?
    public var monthlyLimit: Int
    public init(id: UUID = UUID(), categoryID: UUID? = nil, monthlyLimit: Int) {
        self.id = id; self.categoryID = categoryID; self.monthlyLimit = monthlyLimit
    }
}

public struct Goal: Identifiable, Codable, Hashable {
    public var id: UUID
    public var name: String
    public var targetAmount: Int
    public var savedAmount: Int
    public var deadline: Date
    public init(id: UUID = UUID(), name: String, targetAmount: Int, savedAmount: Int = 0, deadline: Date) {
        self.id = id; self.name = name; self.targetAmount = targetAmount
        self.savedAmount = savedAmount; self.deadline = deadline
    }
    public var progress: Double {
        guard targetAmount > 0 else { return 0 }
        return min(1, max(0, Double(savedAmount) / Double(targetAmount)))
    }
}

public enum Recurrence: String, Codable, CaseIterable { case weekly, monthly }
public struct RecurringTransaction: Identifiable, Codable, Hashable {
    public var id: UUID
    public var template: Transaction
    public var recurrence: Recurrence
    public var nextDate: Date
    public init(id: UUID = UUID(), template: Transaction, recurrence: Recurrence, nextDate: Date) {
        self.id = id; self.template = template; self.recurrence = recurrence; self.nextDate = nextDate
    }
}

public struct AppSnapshot: Codable {
    public var schemaVersion: Int = 1
    public var transactions: [Transaction]
    public var categories: [Category]
    public var accounts: [Account]
    public var budgets: [Budget]
    public var goals: [Goal]
    public var recurring: [RecurringTransaction]
    public var dailyLimit: Int = 500_000
    public var weeklyLimit: Int = 3_500_000
    public var monthlyLimit: Int = 12_000_000
}

public enum FinanceEngine {
    public static func balance(_ transactions: [Transaction], accounts: [Account]) -> Int {
        accounts.reduce(0) { $0 + $1.openingBalance } + transactions.reduce(0) {
            $0 + ($1.type == .income ? $1.amount : -$1.amount)
        }
    }
    public static func total(_ transactions: [Transaction], type: TransactionType, month: Date? = nil) -> Int {
        transactions.filter {
            $0.type == type && (month == nil || Calendar.current.isDate($0.date, equalTo: month!, toGranularity: .month))
        }.reduce(0) { $0 + $1.amount }
    }
    public static func categorySpend(_ transactions: [Transaction], categoryID: UUID, month: Date) -> Int {
        transactions.filter {
            $0.type == .expense && $0.categoryID == categoryID &&
            Calendar.current.isDate($0.date, equalTo: month, toGranularity: .month)
        }.reduce(0) { $0 + $1.amount }
    }
    public static func budgetProgress(spent: Int, limit: Int) -> Double {
        guard limit > 0 else { return 0 }
        return min(1.5, max(0, Double(spent) / Double(limit)))
    }
    public static func budgetLevel(spent: Int, limit: Int) -> String {
        let progress = budgetProgress(spent: spent, limit: limit)
        if progress > 1 { return "over" }
        if progress >= 0.9 { return "critical" }
        if progress >= 0.7 { return "warning" }
        return "safe"
    }
    public static func canDeleteCategory(_ categoryID: UUID, transactions: [Transaction]) -> Bool {
        !transactions.contains { $0.categoryID == categoryID }
    }
    public static func limitAlert(projectedExpense: Int, daily: Int, weekly: Int, monthly: Int, period: String) -> String? {
        let limit = period == "day" ? daily : period == "week" ? weekly : monthly
        guard limit > 0 else { return nil }
        if projectedExpense > limit { return "Vượt hạn mức \\(period)" }
        if Double(projectedExpense) / Double(limit) >= 0.9 { return "Đạt 90% hạn mức \\(period)" }
        return nil
    }
    public static func generateRecurring(_ recurring: [RecurringTransaction], transactions: [Transaction], through: Date = Date()) -> (generated: [Transaction], updated: [RecurringTransaction]) {
        // Idempotent: an existing recurringKey is never generated twice.
        var generated: [Transaction] = []
        var updated = recurring
        let existing = Set(transactions.compactMap(\\.recurringKey))
        for index in updated.indices {
            var item = updated[index]
            while item.nextDate <= through {
                let key = \"\\(item.id.uuidString)-\\(Int(item.nextDate.timeIntervalSince1970))\"
                if !existing.contains(key) {
                    var transaction = item.template
                    transaction.id = UUID()
                    transaction.date = item.nextDate
                    transaction.recurringKey = key
                    generated.append(transaction)
                }
                let component: Calendar.Component = item.recurrence == .weekly ? .weekOfYear : .month
                item.nextDate = Calendar.current.date(byAdding: component, value: 1, to: item.nextDate) ?? item.nextDate
            }
            updated[index] = item
        }
        return (generated, updated)
    }
}

public struct LocalStore {
    public let fileURL: URL
    public init(fileURL: URL) { self.fileURL = fileURL }
    public static var defaultStore: LocalStore {
        let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        return LocalStore(fileURL: folder.appendingPathComponent("spend-smart-data.json"))
    }
    public func save(_ snapshot: AppSnapshot) throws {
        try FileManager.default.createDirectory(at: fileURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        encoder.dateEncodingStrategy = .iso8601
        try encoder.encode(snapshot).write(to: fileURL, options: .atomic)
    }
    public func load() throws -> AppSnapshot {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try decoder.decode(AppSnapshot.self, from: Data(contentsOf: fileURL))
    }
}
"""

TESTS = """import XCTest
@testable import SpendSmartCore

final class SpendSmartCoreTests: XCTestCase {
    func testBalanceAndBudgetThresholds() {
        let account = Account(name: "Tiền mặt", kind: "cash", openingBalance: 5_000_000)
        let category = Category(name: "Ăn uống", symbol: "fork.knife")
        let expense = Transaction(type: .expense, amount: 700_000, categoryID: category.id, accountID: account.id)
        let income = Transaction(type: .income, amount: 2_000_000, categoryID: category.id, accountID: account.id)
        XCTAssertEqual(FinanceEngine.balance([expense, income], accounts: [account]), 6_300_000)
        XCTAssertEqual(FinanceEngine.budgetLevel(spent: 700_000, limit: 1_000_000), "warning")
        XCTAssertEqual(FinanceEngine.budgetLevel(spent: 1_100_000, limit: 1_000_000), "over")
    }
    func testCategoryCannotDeleteWithTransactions() {
        let category = Category(name: "Đi lại", symbol: "car")
        let tx = Transaction(type: .expense, amount: 10, categoryID: category.id, accountID: UUID())
        XCTAssertFalse(FinanceEngine.canDeleteCategory(category.id, transactions: [tx]))
    }
    func testGoalProgressClamped() {
        let goal = Goal(name: "Dự phòng", targetAmount: 100, savedAmount: 120, deadline: Date())
        XCTAssertEqual(goal.progress, 1)
    }
    func testRecurringGenerationIsIdempotent() {
        let account = Account(name: "Bank", kind: "bank")
        let category = Category(name: "Lương", symbol: "banknote")
        let date = Date(timeIntervalSince1970: 0)
        let template = Transaction(type: .income, amount: 100, date: date, categoryID: category.id, accountID: account.id)
        let recurring = RecurringTransaction(template: template, recurrence: .monthly, nextDate: date)
        let first = FinanceEngine.generateRecurring([recurring], transactions: [], through: Date(timeIntervalSince1970: 1))
        let second = FinanceEngine.generateRecurring(first.updated, transactions: first.generated, through: Date(timeIntervalSince1970: 1))
        XCTAssertEqual(first.generated.count, 1)
        XCTAssertTrue(second.generated.isEmpty)
    }
    func testPersistenceRoundTrip() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let store = LocalStore(fileURL: directory.appendingPathComponent("data.json"))
        let category = Category(name: "Nhà ở", symbol: "house")
        let account = Account(name: "Cash", kind: "cash")
        let snapshot = AppSnapshot(transactions: [], categories: [category], accounts: [account], budgets: [], goals: [], recurring: [])
        try store.save(snapshot)
        let restored = try store.load()
        XCTAssertEqual(restored.categories, [category])
    }
}
"""

APP_STATE = """import Foundation
import SwiftUI

@MainActor
final class AppState: ObservableObject {
    @Published var transactions: [Transaction] = []
    @Published var categories: [Category] = []
    @Published var accounts: [Account] = []
    @Published var budgets: [Budget] = []
    @Published var goals: [Goal] = []
    @Published var recurring: [RecurringTransaction] = []
    @Published var currency = "VND"
    @Published var monthStartDay = 1
    @Published var lastError = ""
    @Published var onboardingCompleted = UserDefaults.standard.bool(forKey: "spendSmart.onboarded")
    @Published var dailyLimit = 500_000
    @Published var weeklyLimit = 3_500_000
    @Published var monthlyLimit = 12_000_000
    private let store = LocalStore.defaultStore

    init() { loadOrSeed() }
    var income: Int { FinanceEngine.total(transactions, type: .income, month: Date()) }
    var expense: Int { FinanceEngine.total(transactions, type: .expense, month: Date()) }
    var balance: Int { FinanceEngine.balance(transactions, accounts: accounts) }
    var savingsRate: Int { income > 0 ? max(0, Int(Double(income - expense) / Double(income) * 100)) : 0 }

    func category(_ id: UUID) -> Category { categories.first(where: {$0.id == id}) ?? Category(name: "Khác", symbol: "tag") }
    func account(_ id: UUID) -> Account { accounts.first(where: {$0.id == id}) ?? Account(name: "Chưa chọn", kind: "cash") }
    func spent(_ categoryID: UUID?, month: Date = Date()) -> Int {
        transactions.filter {
            $0.type == .expense && (categoryID == nil || $0.categoryID == categoryID) &&
            Calendar.current.isDate($0.date, equalTo: month, toGranularity: .month)
        }.reduce(0) { $0 + $1.amount }
    }
    func add(_ transaction: Transaction) throws {
        guard transaction.amount > 0 else { throw ValidationError.invalidAmount }
        let calendar = Calendar.current
        let daySpend = transactions.filter { $0.type == .expense && calendar.isDate($0.date, inSameDayAs: transaction.date) }.reduce(transaction.amount) { $0 + $1.amount }
        let weekSpend = transactions.filter { $0.type == .expense && calendar.isDate($0.date, equalTo: transaction.date, toGranularity: .weekOfYear) }.reduce(transaction.amount) { $0 + $1.amount }
        let monthSpend = transactions.filter { $0.type == .expense && calendar.isDate($0.date, equalTo: transaction.date, toGranularity: .month) }.reduce(transaction.amount) { $0 + $1.amount }
        if let alert = FinanceEngine.limitAlert(projectedExpense: daySpend, daily: dailyLimit, weekly: weeklyLimit, monthly: monthlyLimit, period: "day")
            ?? FinanceEngine.limitAlert(projectedExpense: weekSpend, daily: dailyLimit, weekly: weeklyLimit, monthly: monthlyLimit, period: "week")
            ?? FinanceEngine.limitAlert(projectedExpense: monthSpend, daily: dailyLimit, weekly: weeklyLimit, monthly: monthlyLimit, period: "month") {
            lastError = alert
        }
        transactions.append(transaction)
        try save()
    }
    func update(_ transaction: Transaction) throws {
        guard transaction.amount > 0, let index = transactions.firstIndex(where: {$0.id == transaction.id}) else { throw ValidationError.invalidAmount }
        transactions[index] = transaction; try save()
    }
    func deleteTransaction(_ transaction: Transaction) { transactions.removeAll {$0.id == transaction.id}; try? save() }
    func deleteCategory(_ category: Category) {
        guard FinanceEngine.canDeleteCategory(category.id, transactions: transactions) else {
            lastError = "Không thể xóa danh mục đang có giao dịch."; return
        }
        categories.removeAll {$0.id == category.id}; try? save()
    }
    func addBudget(_ budget: Budget) { budgets.append(budget); try? save() }
    func setBudget(categoryID: UUID?, limit: Int) {
        if let index = budgets.firstIndex(where: {$0.categoryID == categoryID}) { budgets[index].monthlyLimit = limit }
        else { budgets.append(Budget(categoryID: categoryID, monthlyLimit: limit)) }
        try? save()
    }
    func addCategory(name: String, symbol: String) {
        guard !name.trimmingCharacters(in: .whitespaces).isEmpty else { return }
        categories.append(Category(name: name, symbol: symbol)); try? save()
    }
    func addAccount(name: String, kind: String, openingBalance: Int) {
        guard !name.trimmingCharacters(in: .whitespaces).isEmpty else { return }
        accounts.append(Account(name: name, kind: kind, openingBalance: openingBalance)); try? save()
    }
    func completeOnboarding(name: String, goal: String) {
        UserDefaults.standard.set(name, forKey: "spendSmart.name")
        UserDefaults.standard.set(goal, forKey: "spendSmart.goal")
        onboardingCompleted = true
        UserDefaults.standard.set(true, forKey: "spendSmart.onboarded")
    }
    func addGoal(_ goal: Goal) { goals.append(goal); try? save() }
    func contribute(to goal: Goal, amount: Int) {
        guard amount > 0, let index = goals.firstIndex(of: goal) else { return }
        goals[index].savedAmount += amount; try? save()
    }
    func generateRecurring() {
        let result = FinanceEngine.generateRecurring(recurring, transactions: transactions)
        transactions.append(contentsOf: result.generated)
        recurring = result.updated
        try? save()
    }
    func resetDemo() { seed(); try? save() }
    func exportCSV() -> String {
        let rows = transactions.map { [dateString($0.date), $0.type.rawValue, String($0.amount), category($0.categoryID).name, account($0.accountID).name, escape($0.merchant), escape($0.note)].joined(separator: ",") }
        return "date,type,amount,category,account,merchant,note\\n" + rows.joined(separator: "\\n")
    }
    func exportJSON() throws -> Data {
        let encoder = JSONEncoder(); encoder.dateEncodingStrategy = .iso8601
        return try encoder.encode(AppSnapshot(schemaVersion: 1, transactions: transactions, categories: categories, accounts: accounts, budgets: budgets, goals: goals, recurring: recurring, dailyLimit: dailyLimit, weeklyLimit: weeklyLimit, monthlyLimit: monthlyLimit))
    }
    func importJSON(_ data: Data) throws {
        let decoder = JSONDecoder(); decoder.dateDecodingStrategy = .iso8601
        let snapshot = try decoder.decode(AppSnapshot.self, from: data)
        transactions = snapshot.transactions; categories = snapshot.categories; accounts = snapshot.accounts
        budgets = snapshot.budgets; goals = snapshot.goals; recurring = snapshot.recurring
        dailyLimit = snapshot.dailyLimit; weeklyLimit = snapshot.weeklyLimit; monthlyLimit = snapshot.monthlyLimit
        try save()
    }
    func save() throws { try store.save(AppSnapshot(schemaVersion: 1, transactions: transactions, categories: categories, accounts: accounts, budgets: budgets, goals: goals, recurring: recurring, dailyLimit: dailyLimit, weeklyLimit: weeklyLimit, monthlyLimit: monthlyLimit)) }
    private func loadOrSeed() {
        do {
            let snapshot = try store.load(); transactions = snapshot.transactions; categories = snapshot.categories
            accounts = snapshot.accounts; budgets = snapshot.budgets; goals = snapshot.goals; recurring = snapshot.recurring
            dailyLimit = snapshot.dailyLimit; weeklyLimit = snapshot.weeklyLimit; monthlyLimit = snapshot.monthlyLimit
            if accounts.isEmpty { seed() }
        } catch { seed() }
    }
    private func seed() {
        let cash = Account(name: "Tiền mặt", kind: "cash", openingBalance: 2_000_000)
        let bank = Account(name: "Ngân hàng", kind: "bank", openingBalance: 12_000_000)
        accounts = [cash, bank]
        categories = [
            Category(name: "Ăn uống", symbol: "fork.knife", color: "#F97316"),
            Category(name: "Đi lại", symbol: "car.fill", color: "#3B82F6"),
            Category(name: "Nhà ở", symbol: "house.fill", color: "#8B5CF6"),
            Category(name: "Lương", symbol: "banknote.fill", color: "#10B981"),
            Category(name: "Giải trí", symbol: "gamecontroller.fill", color: "#EC4899")
        ]
        transactions = [
            Transaction(type: .income, amount: 18_000_000, date: Date(), categoryID: categories[3].id, accountID: bank.id, merchant: "Công ty"),
            Transaction(type: .expense, amount: 850_000, date: Date(), categoryID: categories[0].id, accountID: cash.id, merchant: "Siêu thị"),
            Transaction(type: .expense, amount: 420_000, date: Date().addingTimeInterval(-86400), categoryID: categories[1].id, accountID: cash.id, merchant: "Grab"),
            Transaction(type: .expense, amount: 3_200_000, date: Date().addingTimeInterval(-172800), categoryID: categories[2].id, accountID: bank.id, merchant: "Chủ nhà")
        ]
        budgets = [Budget(categoryID: categories[0].id, monthlyLimit: 5_000_000), Budget(categoryID: categories[1].id, monthlyLimit: 2_000_000), Budget(monthlyLimit: 12_000_000)]
        goals = [Goal(name: "Quỹ khẩn cấp", targetAmount: 30_000_000, savedAmount: 9_000_000, deadline: Calendar.current.date(byAdding: .month, value: 6, to: Date())!)]
        recurring = [RecurringTransaction(template: Transaction(type: .expense, amount: 150_000, categoryID: categories[1].id, accountID: cash.id, merchant: "Gửi xe"), recurrence: .monthly, nextDate: Date())]
    }
    private func dateString(_ date: Date) -> String { date.formatted(date: .numeric, time: .omitted) }
    private func escape(_ value: String) -> String { "\\""+value.replacingOccurrences(of: "\\"", with: "\\"\\"")+"\\"" }
}

enum ValidationError: Error { case invalidAmount }
"""

UI = """import SwiftUI
import PhotosUI
import UIKit
import UniformTypeIdentifiers

@main
struct SpendSmartApp: App {
    @StateObject private var state = AppState()
    var body: some Scene { WindowGroup { RootView().environmentObject(state).preferredColorScheme(nil) } }
}

struct RootView: View {
    @EnvironmentObject var state: AppState
    var body: some View {
        if !state.onboardingCompleted {
            OnboardingView()
        } else {
        TabView {
            OverviewView().tabItem { Label("Tổng quan", systemImage: "chart.bar.fill") }
            TransactionsView().tabItem { Label("Giao dịch", systemImage: "list.bullet.rectangle") }
            BudgetView().tabItem { Label("Ngân sách", systemImage: "gauge") }
            GoalsView().tabItem { Label("Mục tiêu", systemImage: "target") }
            SettingsView().tabItem { Label("Cài đặt", systemImage: "gearshape.fill") }
        }.tint(.blue)
        .alert("Lỗi", isPresented: .constant(!state.lastError.isEmpty)) {
            Button("Đóng") { state.lastError = "" }
        } message: { Text(state.lastError) }
    }
    }
}

struct OverviewView: View {
    @EnvironmentObject var state: AppState
    @State private var showAdd = false
    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 18) {
                    BalanceCard(title: "Số dư hiện tại", value: state.balance, subtitle: "Thu nhập - chi tiêu + số dư mở đầu")
                    LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())]) {
                        MetricCard(title: "Thu tháng", value: state.income, icon: "arrow.down.circle.fill", color: .green)
                        MetricCard(title: "Chi tháng", value: state.expense, icon: "arrow.up.circle.fill", color: .orange)
                        MetricCard(title: "Tỷ lệ tiết kiệm", value: state.savingsRate, percent: true, icon: "leaf.fill", color: .blue)
                        MetricCard(title: "Giao dịch", value: state.transactions.count, percent: false, icon: "doc.text.fill", color: .purple)
                    }
                    SectionCard(title: "Ngân sách tháng") {
                        ForEach(state.budgets.prefix(4)) { budget in BudgetRow(budget: budget) }
                    }
                    ReportCard()
                    SectionCard(title: "Gần đây") {
                        ForEach(state.transactions.sorted {$0.date > $1.date}.prefix(6)) { transaction in
                            TransactionRow(transaction: transaction)
                        }

                    }
                }.padding()
            }.navigationTitle("Tài chính")
            .toolbar { Button { showAdd = true } label: { Image(systemName: "plus.circle.fill").font(.title2) } }
            .sheet(isPresented: $showAdd) { TransactionForm() }
        }
    }
}

struct ReportCard: View {
    @EnvironmentObject var state: AppState
    var categoryTotals: [(String, Int)] {
        state.categories.map { category in
            (category.name, state.spent(category.id))
        }.filter { $0.1 > 0 }.sorted { $0.1 > $1.1 }
    }
    var body: some View {
        SectionCard(title: "Báo cáo tháng") {
            let maximum = max(categoryTotals.map(\\.1).max() ?? 1, 1)
            ForEach(categoryTotals, id: \\.0) { item in
                VStack(alignment: .leading) {
                    HStack { Text(item.0); Spacer(); Text(item.1.formatted()) }
                    GeometryReader { geometry in
                        Capsule().fill(.blue).frame(width: geometry.size.width * CGFloat(item.1) / CGFloat(maximum))
                    }.frame(height: 8).background(Capsule().fill(.gray.opacity(0.15)))
                }
            }
            Text("Thu / chi / savings được tính theo tháng hiện tại.").font(.caption).foregroundStyle(.secondary)
        }
    }
}

struct OnboardingView: View {
    @EnvironmentObject var state: AppState
    @State private var name = ""
    @State private var goal = "Xây quỹ khẩn cấp 6 tháng"
    var body: some View {
        VStack(spacing: 24) {
            Spacer()
            Image(systemName: "wallet.bifold.fill").font(.system(size: 68)).foregroundStyle(.blue)
            Text("AVCO Spend Smart").font(.largeTitle.bold())
            Text("Quản lý chi tiêu local, rõ ràng và riêng tư.").multilineTextAlignment(.center).foregroundStyle(.secondary)
            TextField("Tên hiển thị", text: $name).textFieldStyle(.roundedBorder)
            TextField("Mục tiêu tài chính đầu", text: $goal).textFieldStyle(.roundedBorder)
            LabeledContent("Đơn vị tiền", value: "VND")
            Button("Bắt đầu dùng DEMO") { state.completeOnboarding(name: name.isEmpty ? "Người dùng" : name, goal: goal) }.buttonStyle(.borderedProminent).controlSize(.large)
            Text("Dữ liệu DEMO, chỉ lưu trong thiết bị; không kết nối tài khoản thật. Dynamic Type và VoiceOver được hỗ trợ.").font(.caption).foregroundStyle(.secondary).multilineTextAlignment(.center)
            Spacer()
        }.padding(28)
    }
}

struct BalanceCard: View {
    let title: String; let value: Int; let subtitle: String
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title).font(.headline).foregroundStyle(.white.opacity(0.8))
            Text(value.formatted(.currency(code: "VND"))).font(.system(size: 34, weight: .bold, design: .rounded)).foregroundStyle(.white)
            Text(subtitle).font(.caption).foregroundStyle(.white.opacity(0.75))
        }.frame(maxWidth: .infinity, alignment: .leading).padding(22)
        .background(LinearGradient(colors: [.blue, .indigo], startPoint: .topLeading, endPoint: .bottomTrailing), in: RoundedRectangle(cornerRadius: 24))
    }
}

struct MetricCard: View {
    let title: String; let value: Int; var percent = false; let icon: String; let color: Color
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Image(systemName: icon).foregroundStyle(color)
            Text(title).font(.caption).foregroundStyle(.secondary)
            Text(percent ? "\\(value)%" : value.formatted(.currency(code: "VND"))).font(.headline)
        }.frame(maxWidth: .infinity, alignment: .leading).padding().background(.background, in: RoundedRectangle(cornerRadius: 18)).shadow(color: .black.opacity(0.05), radius: 8)
    }
}

struct SectionCard<Content: View>: View {
    let title: String; @ViewBuilder let content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 12) { Text(title).font(.headline); content }
        .frame(maxWidth: .infinity, alignment: .leading).padding()
        .background(Color(.secondarySystemBackground), in: RoundedRectangle(cornerRadius: 18))
    }
}

struct TransactionsView: View {
    @EnvironmentObject var state: AppState
    @State private var query = ""
    @State private var type = 0
    @State private var showAdd = false
    var filtered: [Transaction] {
        state.transactions.filter {
            (type == 0 || (type == 1 ? $0.type == .income : $0.type == .expense)) &&
            (query.isEmpty || $0.merchant.localizedCaseInsensitiveContains(query) || $0.note.localizedCaseInsensitiveContains(query) || state.category($0.categoryID).name.localizedCaseInsensitiveContains(query))
        }.sorted {$0.date > $1.date}
    }
    var body: some View {
        NavigationStack {
            List {
                Picker("Loại", selection: $type) { Text("Tất cả").tag(0); Text("Thu").tag(1); Text("Chi").tag(2) }.pickerStyle(.segmented)
                ForEach(filtered) { transaction in
                    TransactionRow(transaction: transaction)
                }.onDelete { offsets in offsets.forEach { state.deleteTransaction(filtered[$0]) } }
            }.searchable(text: $query).navigationTitle("Giao dịch")
            .toolbar { Button { showAdd = true } label: { Label("Thêm", systemImage: "plus") } }
            .sheet(isPresented: $showAdd) { TransactionForm() }
        }
    }
}

struct TransactionRow: View {
    @EnvironmentObject var state: AppState
    let transaction: Transaction
    @State private var showEdit = false
    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: state.category(transaction.categoryID).symbol).frame(width: 38, height: 38).background(transaction.type == .income ? .green.opacity(0.13) : .orange.opacity(0.13)).clipShape(RoundedRectangle(cornerRadius: 10))
            VStack(alignment: .leading) { Text(transaction.merchant.isEmpty ? state.category(transaction.categoryID).name : transaction.merchant).font(.subheadline.weight(.semibold)); Text(transaction.date.formatted(date: .abbreviated, time: .omitted)).font(.caption).foregroundStyle(.secondary) }
            Spacer()
            Text((transaction.type == .expense ? "-" : "+") + transaction.amount.formatted(.currency(code: "VND"))).foregroundColor(transaction.type == .expense ? .primary : .green).font(.subheadline.bold())
        }.padding(.vertical, 3).contentShape(Rectangle()).onTapGesture { showEdit = true }
        .sheet(isPresented: $showEdit) { TransactionForm(editing: transaction) }
        .accessibilityElement(children: .combine).accessibilityLabel("\\(state.category(transaction.categoryID).name), \\(transaction.amount) đồng")
    }
}

struct TransactionForm: View {
    @EnvironmentObject var state: AppState
    @Environment(\\.dismiss) var dismiss
    @State private var type = TransactionType.expense
    @State private var amount = ""
    @State private var merchant = ""
    @State private var note = ""
    @State private var date = Date()
    @State private var categoryID = UUID()
    @State private var accountID = UUID()
    @State private var photoItem: PhotosPickerItem?
    @State private var receiptData: Data?
    @State private var showCamera = false
    private var editing: Transaction?
    init(editing: Transaction? = nil) { self.editing = editing }
    var body: some View {
        NavigationStack {
            Form {
                Picker("Loại giao dịch", selection: $type) { ForEach(TransactionType.allCases, id: \\.self) { Text($0 == .income ? "Thu nhập" : "Chi tiêu").tag($0) } }.pickerStyle(.segmented)
                TextField("Số tiền", text: $amount).keyboardType(.numberPad)
                Picker("Danh mục", selection: $categoryID) { ForEach(state.categories) { Text($0.name).tag($0.id) } }
                Picker("Tài khoản", selection: $accountID) { ForEach(state.accounts) { Text($0.name).tag($0.id) } }
                TextField("Đơn vị/merchant", text: $merchant)
                DatePicker("Ngày", selection: $date, displayedComponents: .date)
                TextField("Ghi chú", text: $note)
                PhotosPicker(selection: $photoItem, matching: .images) { Label("Chọn ảnh hóa đơn · chưa OCR", systemImage: "doc.text.viewfinder") }
                Button { showCamera = true } label: { Label("Chụp ảnh hóa đơn · chưa OCR", systemImage: "camera.fill") }
                if let receiptData, let image = UIImage(data: receiptData) { Image(uiImage: image).resizable().scaledToFit().frame(maxHeight: 160).clipShape(RoundedRectangle(cornerRadius: 12)) }
            }.navigationTitle("Thêm giao dịch")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Hủy") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("Lưu") { save() }.disabled((Int(amount) ?? 0) <= 0) }
            }
        }.onAppear {
            if let editing { type = editing.type; amount = String(editing.amount); merchant = editing.merchant; note = editing.note; date = editing.date; categoryID = editing.categoryID; accountID = editing.accountID }
            if categoryID != state.categories.first?.id { categoryID = state.categories.first?.id ?? UUID() }
            if accountID != state.accounts.first?.id { accountID = state.accounts.first?.id ?? UUID() }
        }.onChange(of: photoItem) { _, item in Task { receiptData = try? await item?.loadTransferable(type: Data.self) } }
        .sheet(isPresented: $showCamera) { CameraPicker(imageData: $receiptData) }
    }
    private func save() {
        guard let value = Int(amount), value > 0 else { state.lastError = "Số tiền phải lớn hơn 0."; return }
        var receiptPath: String?
        if let receiptData {
            let filename = "receipt-\\(UUID().uuidString).jpg"
            let url = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent(filename)
            try? receiptData.write(to: url); receiptPath = filename
        }
        do {
            if let editing { try state.update(Transaction(id: editing.id, type: type, amount: value, date: date, categoryID: categoryID, accountID: accountID, merchant: merchant, note: note, receiptPath: receiptPath ?? editing.receiptPath)) }
            else { try state.add(Transaction(type: type, amount: value, date: date, categoryID: categoryID, accountID: accountID, merchant: merchant, note: note, receiptPath: receiptPath)) }
            dismiss()
        }
        catch { state.lastError = "Không thể lưu giao dịch." }
    }

    struct CameraPicker: UIViewControllerRepresentable {
        @Binding var imageData: Data?
        @Environment(\\.dismiss) private var dismiss
        func makeUIViewController(context: Context) -> UIImagePickerController {
            let picker = UIImagePickerController()
            picker.sourceType = UIImagePickerController.isSourceTypeAvailable(.camera) ? .camera : .photoLibrary
            picker.delegate = context.coordinator
            return picker
        }
        func updateUIViewController(_ controller: UIImagePickerController, context: Context) {}
        func makeCoordinator() -> Coordinator { Coordinator(self) }
        final class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
            let parent: CameraPicker
            init(_ parent: CameraPicker) { self.parent = parent }
            func imagePickerController(_ picker: UIImagePickerController, didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey : Any]) {
                if let image = info[.originalImage] as? UIImage { parent.imageData = image.jpegData(compressionQuality: 0.8) }
                parent.dismiss()
            }
            func imagePickerControllerDidCancel(_ picker: UIImagePickerController) { parent.dismiss() }
        }
    }
}

struct BudgetView: View {
    @EnvironmentObject var state: AppState
    @State private var showBudget = false
    var body: some View {
        NavigationStack {
            List {
                Section("Tổng hạn mức tháng") {
                    let totalBudget = state.budgets.first(where: {$0.categoryID == nil})
                    BudgetRow(budget: totalBudget ?? Budget(monthlyLimit: max(state.expense, 1)))
                }
                Section("Theo danh mục") { ForEach(state.budgets.filter {$0.categoryID != nil}) { BudgetRow(budget: $0) } }
                Section("Hạn mức mặc định") {
                    Label("Ngày: 500.000 VND", systemImage: "sun.max.fill")
                    Label("Tuần: 3.500.000 VND", systemImage: "calendar")
                    Text("Ứng dụng cảnh báo khi giao dịch mới làm vượt hạn mức.").font(.caption).foregroundStyle(.secondary)
                }
            }.navigationTitle("Ngân sách")
            .toolbar { Button { showBudget = true } label: { Image(systemName: "plus") } }
            .sheet(isPresented: $showBudget) { BudgetForm() }
        }

    }
}

struct BudgetForm: View {
    @EnvironmentObject var state: AppState
    @Environment(\\.dismiss) var dismiss
    @State private var categoryIndex = 0
    @State private var amount = ""
    var body: some View {
        NavigationStack { Form {
            Picker("Phạm vi", selection: $categoryIndex) {
                Text("Tổng tháng").tag(0)
                ForEach(Array(state.categories.enumerated()), id: \\.element.id) { index, category in Text(category.name).tag(index + 1) }
            }
            TextField("Hạn mức VND", text: $amount).keyboardType(.numberPad)
        }.navigationTitle("Cập ngân sách").toolbar {
            Button("Lưu") {
                guard let value=Int(amount), value>0 else { return }
                let categoryID = categoryIndex == 0 ? nil : state.categories[categoryIndex - 1].id
                state.setBudget(categoryID: categoryID, limit: value); dismiss()
            }
        }}
    }
}

struct BudgetRow: View {
    @EnvironmentObject var state: AppState
    let budget: Budget
    var spent: Int { state.spent(budget.categoryID) }
    var level: String { FinanceEngine.budgetLevel(spent: spent, limit: budget.monthlyLimit) }
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack { Text(budget.categoryID == nil ? "Tổng chi tiêu" : state.category(budget.categoryID!).name); Spacer(); Text("\\(spent.formatted()) / \\(budget.monthlyLimit.formatted()) VND").font(.caption) }
            ProgressView(value: min(1, FinanceEngine.budgetProgress(spent: spent, limit: budget.monthlyLimit)))
                .tint(level == "over" ? .red : level == "critical" ? .orange : .blue)
            if level != "safe" { Label(level == "over" ? "Đã vượt hạn mức" : "Sắp đạt hạn mức", systemImage: "exclamationmark.triangle.fill").font(.caption).foregroundStyle(level == "over" ? .red : .orange) }
        }.padding(.vertical, 5)
    }
}

struct GoalsView: View {
    @EnvironmentObject var state: AppState
    @State private var showAdd = false
    var body: some View {
        NavigationStack {
            List {
                ForEach(state.goals) { goal in
                    VStack(alignment: .leading, spacing: 8) {
                        HStack { Text(goal.name).font(.headline); Spacer(); Text("\\(Int(goal.progress * 100))%") }
                        ProgressView(value: goal.progress)
                        Text("\\(goal.savedAmount.formatted()) / \\(goal.targetAmount.formatted()) VND").font(.caption).foregroundStyle(.secondary)
                        Button("Đóng góp 100.000 VND") { state.contribute(to: goal, amount: 100_000) }
                    }.padding(.vertical, 7)
                }
            }.navigationTitle("Mục tiêu")
            .toolbar { Button { showAdd = true } label: { Image(systemName: "plus") } }
            .sheet(isPresented: $showAdd) { GoalForm() }
        }
    }
}

struct GoalForm: View {
    @EnvironmentObject var state: AppState
    @Environment(\\.dismiss) var dismiss
    @State private var name = ""; @State private var target = ""; @State private var deadline = Date()
    var body: some View { NavigationStack { Form { TextField("Tên mục tiêu", text: $name); TextField("Số tiền", text: $target).keyboardType(.numberPad); DatePicker("Hạn hoàn thành", selection: $deadline, displayedComponents: .date) }.navigationTitle("Mục tiêu mới").toolbar { Button("Lưu") { if !name.isEmpty, let value=Int(target), value>0 { state.addGoal(Goal(name:name,targetAmount:value,deadline:deadline)); dismiss() } } } } }
}

struct SettingsView: View {
    @EnvironmentObject var state: AppState
    @State private var showReset = false
    @State private var showCategory = false
    @State private var showAccount = false
    @State private var showImport = false
    var body: some View {
        NavigationStack {
            List {
                Section("Hồ sơ") { LabeledContent("Tên", value: "Người dùng DEMO"); LabeledContent("Đơn vị tiền", value: state.currency); Stepper("Ngày bắt đầu tháng: \\(state.monthStartDay)", value: $state.monthStartDay, in: 1...28) }
                Section("Tài khoản") { ForEach(state.accounts) { account in LabeledContent(account.name, value: account.kind) } }
                Section("Danh mục") {
                    ForEach(state.categories) { category in
                        HStack { Image(systemName: category.symbol); Text(category.name) }
                    }.onDelete { offsets in offsets.forEach { state.deleteCategory(state.categories[$0]) } }
                    Button("Thêm danh mục") { showCategory = true }
                }
                Section("Tài khoản quản lý") {
                    Button("Thêm tài khoản") { showAccount = true }
                }
                Section("Hạn mức cảnh báo") {
                    TextField("Theo ngày", value: $state.dailyLimit, format: .number).keyboardType(.numberPad)
                    TextField("Theo tuần", value: $state.weeklyLimit, format: .number).keyboardType(.numberPad)
                    TextField("Theo tháng", value: $state.monthlyLimit, format: .number).keyboardType(.numberPad)
                }
                Section("Dữ liệu local") {
                    Button("Sinh giao dịch định kỳ đến hôm nay") { state.generateRecurring() }
                    ShareLink(item: state.exportCSV(), preview: SharePreview("Spend Smart.csv")) { Label("Xuất CSV", systemImage: "square.and.arrow.up") }
                    if let data = try? state.exportJSON() { ShareLink(item: data, preview: SharePreview("Spend-Smart-Backup.json")) { Label("Sao lưu JSON", systemImage: "externaldrive.fill") } }
                    Button("Nhập JSON backup") { showImport = true }
                    Text("Mọi dữ liệu chỉ lưu trên thiết bị. Ảnh hóa đơn chưa OCR.").font(.caption).foregroundStyle(.secondary)
                }
                Section { Button("Xóa dữ liệu và nạp DEMO", role: .destructive) { showReset = true } }
            }.navigationTitle("Cài đặt")
            .sheet(isPresented: $showCategory) { CategoryForm() }
            .sheet(isPresented: $showAccount) { AccountForm() }
            .fileImporter(isPresented: $showImport, allowedContentTypes: [.json]) { result in
                if case .success(let url) = result, url.startAccessingSecurityScopedResource() {
                    defer { url.stopAccessingSecurityScopedResource() }
                    do { try state.importJSON(Data(contentsOf: url)) }
                    catch { state.lastError = "Không thể nhập backup JSON." }
                }
            }
            .confirmationDialog("Đặt lại dữ liệu?", isPresented: $showReset, titleVisibility: .visible) {
                Button("Xóa và nạp DEMO", role: .destructive) { state.resetDemo() }
                Button("Hủy", role: .cancel) {}
            }
        }
    }
}

struct CategoryForm: View {
    @EnvironmentObject var state: AppState
    @Environment(\\.dismiss) var dismiss
    @State private var name = ""
    @State private var symbol = "tag.fill"
    var body: some View { NavigationStack { Form { TextField("Tên danh mục", text: $name); TextField("SF Symbol", text: $symbol) }.navigationTitle("Danh mục mới").toolbar { Button("Lưu") { state.addCategory(name: name, symbol: symbol); dismiss() } } } }
}

struct AccountForm: View {
    @EnvironmentObject var state: AppState
    @Environment(\\.dismiss) var dismiss
    @State private var name = ""
    @State private var kind = "cash"
    @State private var opening = ""
    var body: some View { NavigationStack { Form { TextField("Tên tài khoản", text: $name); Picker("Loại", selection: $kind) { Text("Tiền mặt").tag("cash"); Text("Ngân hàng").tag("bank"); Text("Ví điện tử").tag("wallet") }; TextField("Số dư mở đầu", text: $opening).keyboardType(.numberPad) }.navigationTitle("Tài khoản mới").toolbar { Button("Lưu") { state.addAccount(name: name, kind: kind, openingBalance: Int(opening) ?? 0); dismiss() } } } }
}
"""

PBXPROJ = """// !$*UTF8*$!
{
 archiveVersion = 1;
 classes = {};
 objectVersion = 77;
 objects = {
  1AAA00000000000000000001 = {isa = PBXProject; buildConfigurationList = 1AAA00000000000000000002; compatibilityVersion = "Xcode 15.0"; mainGroup = 1AAA00000000000000000003; targets = (1AAA00000000000000000004,);};
  1AAA00000000000000000002 = {isa = XCConfigurationList; buildConfigurations = (1AAA00000000000000000005,1AAA00000000000000000006,); defaultConfigurationIsVisible = 0; defaultConfigurationName = Release;};
  1AAA00000000000000000005 = {isa = XCBuildConfiguration; buildSettings = {CLANG_ENABLE_MODULES=YES; SWIFT_VERSION=5.0;}; name = Debug;};
  1AAA00000000000000000006 = {isa = XCBuildConfiguration; buildSettings = {CLANG_ENABLE_MODULES=YES; SWIFT_VERSION=5.0;}; name = Release;};
  1AAA00000000000000000003 = {isa = PBXGroup; children = (1AAA00000000000000000007,); sourceTree = "<group>";};
  1AAA00000000000000000004 = {isa = PBXNativeTarget; buildConfigurationList = 1AAA00000000000000000008; buildPhases = (1AAA00000000000000000009,1AAA0000000000000000000A,); buildRules = (); dependencies = (); name = SpendSmart; productName = SpendSmart; productReference = 1AAA0000000000000000000B; productType = "com.apple.product-type.application";};
  1AAA00000000000000000008 = {isa = XCConfigurationList; buildConfigurations = (1AAA0000000000000000000C,1AAA0000000000000000000D,); defaultConfigurationIsVisible = 0; defaultConfigurationName = Debug;};
  1AAA0000000000000000000C = {isa = XCBuildConfiguration; buildSettings = {ASSETCATALOG_COMPILER_APPICON_NAME=AppIcon; CODE_SIGNING_ALLOWED=NO; CURRENT_PROJECT_VERSION=1; GENERATE_INFOPLIST_FILE=YES; INFOPLIST_KEY_NSPhotoLibraryUsageDescription="Chọn ảnh hóa đơn"; INFOPLIST_KEY_UILaunchScreen_Generation=YES; IPHONEOS_DEPLOYMENT_TARGET=17.0; MARKETING_VERSION=1.0; PRODUCT_BUNDLE_IDENTIFIER=com.avco.spendsmart; PRODUCT_NAME="$(TARGET_NAME)"; SDKROOT=iphoneos; SWIFT_EMIT_LOC_STRINGS=YES; SWIFT_VERSION=5.9; TARGETED_DEVICE_FAMILY="1,2";}; name = Debug;};
  1AAA0000000000000000000D = {isa = XCBuildConfiguration; buildSettings = {ASSETCATALOG_COMPILER_APPICON_NAME=AppIcon; CODE_SIGNING_ALLOWED=NO; CURRENT_PROJECT_VERSION=1; GENERATE_INFOPLIST_FILE=YES; INFOPLIST_KEY_NSPhotoLibraryUsageDescription="Chọn ảnh hóa đơn"; INFOPLIST_KEY_UILaunchScreen_Generation=YES; IPHONEOS_DEPLOYMENT_TARGET=17.0; MARKETING_VERSION=1.0; PRODUCT_BUNDLE_IDENTIFIER=com.avco.spendsmart; PRODUCT_NAME="$(TARGET_NAME)"; SDKROOT=iphoneos; SWIFT_EMIT_LOC_STRINGS=YES; SWIFT_VERSION=5.9; TARGETED_DEVICE_FAMILY="1,2";}; name = Release;};
  1AAA00000000000000000007 = {isa = PBXGroup; children = (1AAA0000000000000000000E,1AAA0000000000000000000F,1AAA00000000000000000010,1AAA00000000000000000014,); path = SpendSmart; sourceTree = "<group>";};
  1AAA0000000000000000000E = {isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = SpendSmartApp.swift; sourceTree = "<group>";};
  1AAA0000000000000000000F = {isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = Core.swift; sourceTree = "<group>";};
  1AAA00000000000000000010 = {isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = Views.swift; sourceTree = "<group>";};
  1AAA00000000000000000014 = {isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = AppState.swift; sourceTree = "<group>";};
  1AAA00000000000000000009 = {isa = PBXSourcesBuildPhase; files = (1AAA00000000000000000011,1AAA00000000000000000012,1AAA00000000000000000013,1AAA00000000000000000015,);};
  1AAA0000000000000000000A = {isa = PBXResourcesBuildPhase; files = ();};
  1AAA00000000000000000011 = {isa = PBXBuildFile; fileRef = 1AAA0000000000000000000E;};
  1AAA00000000000000000012 = {isa = PBXBuildFile; fileRef = 1AAA0000000000000000000F;};
  1AAA00000000000000000013 = {isa = PBXBuildFile; fileRef = 1AAA00000000000000000010;};
  1AAA00000000000000000015 = {isa = PBXBuildFile; fileRef = 1AAA00000000000000000014;};
  1AAA0000000000000000000B = {isa = PBXFileReference; explicitFileType = wrapper.application; includeInIndex = 0; path = SpendSmart.app; sourceTree = BUILT_PRODUCTS_DIR;};
 };
 rootObject = 1AAA00000000000000000001;
}
"""

README = """# AVCO Spend Smart

Native SwiftUI personal finance MVP for iOS 17+.

## Build
```bash
swift test
xcodebuild -project AVCO_Spend_Smart.xcodeproj -scheme SpendSmart -configuration Debug -sdk iphonesimulator CODE_SIGNING_ALLOWED=NO build
```

## Product scope
- Overview dashboard, transaction management/search/filter.
- Photo receipt picker with explicit no-OCR limitation.
- Accounts, categories, budgets and warning thresholds.
- Goals, recurring transactions and idempotent generation.
- Local JSON persistence, JSON backup and CSV export.
- Dark mode, Dynamic Type and VoiceOver-oriented labels.
- No backend, telemetry or real financial institution connection.
"""


def ios_finance_files() -> list[dict[str, str]]:
    app_state_parts = APP_STATE.split("// APP UI BOUNDARY")
    return [
        {"path": "Package.swift", "content": PACKAGE},
        {"path": "Sources/SpendSmartCore/Core.swift", "content": CORE},
        {"path": "Tests/SpendSmartCoreTests/SpendSmartCoreTests.swift", "content": TESTS},
        {"path": "SpendSmart/Core.swift", "content": CORE},
        {"path": "SpendSmart/AppState.swift", "content": APP_STATE},
        {"path": "SpendSmart/Views.swift", "content": UI},
        {"path": "SpendSmart/SpendSmartApp.swift", "content": "import SwiftUI\n\n// App entry point is in Views.swift for the Xcode target.\n"},
        {"path": "AVCO_Spend_Smart.xcodeproj/project.pbxproj", "content": PBXPROJ},
        {"path": "README.md", "content": README},
    ]
