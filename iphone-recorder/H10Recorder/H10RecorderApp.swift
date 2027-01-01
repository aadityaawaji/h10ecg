// Records raw Polar H10 packets on an iPhone, in the same .jsonl format as record.py.
// Needs, in the app target's settings:
//   Info tab:                 Privacy - Bluetooth Always Usage Description
//   Signing & Capabilities:   Background Modes > Uses Bluetooth LE accessories

import Combine
import CoreBluetooth
import Foundation
import SwiftUI

@main
struct H10RecorderApp: App {
    var body: some Scene {
        WindowGroup { RecorderView() }
    }
}

struct RecorderView: View {
    @StateObject private var recorder = Recorder()

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Text(recorder.status).font(.headline)
                    if let warning = recorder.warning {
                        Text(warning).foregroundStyle(.red)
                    }
                    LabeledContent("Heart rate", value: recorder.bpm > 0 ? "\(recorder.bpm)" : "-")
                    LabeledContent("ECG packets", value: "\(recorder.ecgPackets)")
                    LabeledContent("Link drops", value: "\(recorder.drops)")
                    LabeledContent("Last ECG packet") {
                        if let last = recorder.lastPacket { Text(last, style: .time) } else { Text("-") }
                    }
                    Button(recorder.recording ? "Stop" : "Start recording") {
                        if recorder.recording { recorder.stop() } else { recorder.start() }
                    }
                    .font(.title2.bold())
                    .frame(maxWidth: .infinity, minHeight: 60)
                    .disabled(recorder.stopping)
                }
                Section("Recordings") {
                    ForEach(recorder.files, id: \.self) { file in
                        ShareLink(item: file) { Text(file.lastPathComponent) }
                    }
                }
            }
            .navigationTitle("H10 Recorder")
        }
    }
}

final class Recorder: NSObject, ObservableObject, CBCentralManagerDelegate, CBPeripheralDelegate {
    @Published var status = "Ready"
    @Published var warning: String?
    @Published var bpm = 0
    @Published var ecgPackets = 0
    @Published var drops = 0
    @Published var lastPacket: Date?
    @Published var recording = false
    @Published var stopping = false
    @Published var files: [URL] = []

    private let heartService = CBUUID(string: "180D")
    private let heartRate = CBUUID(string: "2A37")
    private let polarService = CBUUID(string: "FB005C80-02E7-F387-1CAD-8ACD2D8DF0C8")
    private let control = CBUUID(string: "FB005C81-02E7-F387-1CAD-8ACD2D8DF0C8")
    private let ecgData = CBUUID(string: "FB005C82-02E7-F387-1CAD-8ACD2D8DF0C8")

    // start, ECG, [sample rate: 1 value, 130 Hz], [resolution: 1 value, 14 bits]
    private let startECG = Data([0x02, 0x00, 0x00, 0x01, 0x82, 0x00, 0x01, 0x01, 0x0E, 0x00])
    private let stopECG = Data([0x03, 0x00])

    private var central: CBCentralManager!
    private var strap: CBPeripheral?
    private var controlPoint: CBCharacteristic?
    private var file: FileHandle?
    private var linked = false      // connected right now
    private var setupSent = false   // commands sent on this connection
    private var streamOn = false    // the strap confirmed it is streaming ECG

    override init() {
        super.init()
        central = CBCentralManager(delegate: self, queue: .main)
        refreshFiles()
    }

    // MARK: Buttons

    func start() {
        guard central.state == .poweredOn else {
            status = "Bluetooth is off or not allowed. Check Settings."
            return
        }
        let name = DateFormatter()
        name.locale = Locale(identifier: "en_US_POSIX")
        name.dateFormat = "yyyy-MM-dd_HH-mm-ss"
        let url = folder.appendingPathComponent("\(name.string(from: Date())).jsonl")
        // This protection level keeps the file writable while the phone is locked.
        let made = FileManager.default.createFile(
            atPath: url.path, contents: nil,
            attributes: [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication])
        guard made, let handle = try? FileHandle(forWritingTo: url) else {
            status = "Couldn't create the recording file."
            return
        }
        file = handle
        warning = nil
        bpm = 0
        ecgPackets = 0
        drops = 0
        lastPacket = nil
        streamOn = false
        recording = true
        findStrap()
    }

    func stop() {
        stopping = true
        guard linked, streamOn, let strap, let controlPoint else {
            finish()
            return
        }
        status = "Stopping..."
        strap.writeValue(stopECG, for: controlPoint, type: .withResponse)
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) { [weak self] in
            guard let self, self.stopping else { return }
            self.finish()
        }
    }

    private func finish() {
        warning = streamOn
            ? "The strap didn't confirm it stopped. Stay close, tap Start, wait for Recording, then tap Stop."
            : nil
        recording = false
        stopping = false
        status = "Saved \(ecgPackets) ECG packets"
        central.stopScan()
        if let strap { central.cancelPeripheralConnection(strap) }
        strap = nil
        controlPoint = nil
        linked = false
        try? file?.close()
        file = nil
        refreshFiles()
    }

    // MARK: Saving

    private var folder: URL {
        FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
    }

    private func refreshFiles() {
        let all = (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? []
        files = all.filter { $0.pathExtension == "jsonl" }
            .sorted { $0.lastPathComponent > $1.lastPathComponent }
    }

    /// One line per packet, written straight away so a crash can't lose the run.
    private func save(_ channel: String, _ data: Data = Data()) {
        // This clock keeps counting while the phone sleeps.
        let seconds = Double(clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)) / 1e9
        let hex = data.map { String(format: "%02x", $0) }.joined()
        let line = "{\"t\": \(seconds), \"ch\": \"\(channel)\", \"hex\": \"\(hex)\"}\n"
        do {
            try file?.write(contentsOf: Data(line.utf8))
        } catch {
            warning = "Couldn't save to the phone: \(error.localizedDescription)"
        }
    }

    // MARK: Connecting

    private func findStrap() {
        status = "Looking for the strap..."
        let known = central.retrieveConnectedPeripherals(withServices: [heartService])
        if let found = known.first(where: { ($0.name ?? "").hasPrefix("Polar H10") }) {
            connect(found)
        } else {
            central.scanForPeripherals(withServices: nil)
        }
    }

    private func connect(_ peripheral: CBPeripheral) {
        central.stopScan()
        strap = peripheral
        peripheral.delegate = self
        // This request never times out, so it also works as the reconnect.
        central.connect(peripheral)
    }

    private func linkLost() {
        if linked && recording {
            save("disconnected")
            drops += 1
        }
        linked = false
        controlPoint = nil
    }

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        if central.state == .poweredOn {
            if recording && !linked { findStrap() }
        } else if recording {
            linkLost()
            status = "Bluetooth is off or not allowed."
        }
    }

    func centralManager(_ central: CBCentralManager, didDiscover peripheral: CBPeripheral,
                        advertisementData: [String: Any], rssi RSSI: NSNumber) {
        let name = advertisementData[CBAdvertisementDataLocalNameKey] as? String ?? peripheral.name ?? ""
        guard recording, strap == nil || !linked, name.hasPrefix("Polar H10") else { return }
        connect(peripheral)
    }

    func centralManager(_ central: CBCentralManager, didConnect peripheral: CBPeripheral) {
        guard recording else { return }
        linked = true
        setupSent = false
        save("connected")
        status = "Connected. Setting up..."
        peripheral.discoverServices([heartService, polarService])
    }

    func centralManager(_ central: CBCentralManager, didFailToConnect peripheral: CBPeripheral, error: Error?) {
        if recording { central.connect(peripheral) }
    }

    func centralManager(_ central: CBCentralManager, didDisconnectPeripheral peripheral: CBPeripheral, error: Error?) {
        guard recording, peripheral == strap else { return }
        linkLost()
        if stopping {
            finish()
        } else {
            status = "Link lost. Reconnecting..."
            central.connect(peripheral)
        }
    }

    // MARK: Setting up the stream

    func peripheral(_ peripheral: CBPeripheral, didDiscoverServices error: Error?) {
        for service in peripheral.services ?? [] {
            peripheral.discoverCharacteristics([heartRate, control, ecgData], for: service)
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverCharacteristicsFor service: CBService, error: Error?) {
        for item in service.characteristics ?? [] {
            if item.uuid == control { controlPoint = item }
            peripheral.setNotifyValue(true, for: item)
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didUpdateNotificationStateFor characteristic: CBCharacteristic,
                    error: Error?) {
        if let error {
            warning = "Bluetooth setup problem: \(error.localizedDescription)"
            return
        }
        // Once all three channels are on, clear any old stream. Its reply triggers the start.
        let ready = (peripheral.services ?? []).flatMap { $0.characteristics ?? [] }
            .filter { $0.isNotifying }.map(\.uuid)
        if !setupSent, let controlPoint,
           ready.contains(heartRate), ready.contains(control), ready.contains(ecgData) {
            setupSent = true
            peripheral.writeValue(stopECG, for: controlPoint, type: .withResponse)
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didWriteValueFor characteristic: CBCharacteristic, error: Error?) {
        if let error { warning = "The strap rejected a command: \(error.localizedDescription)" }
    }

    // MARK: Packets

    func peripheral(_ peripheral: CBPeripheral, didUpdateValueFor characteristic: CBCharacteristic, error: Error?) {
        guard recording, let data = characteristic.value else { return }
        let bytes = [UInt8](data)
        if characteristic.uuid == ecgData {
            save("ecg", data)
            ecgPackets += 1
            lastPacket = Date()
        } else if characteristic.uuid == heartRate {
            save("hr", data)
            if bytes.count >= 2 { bpm = Int(bytes[1]) }
        } else if characteristic.uuid == control {
            handleReply(bytes, from: peripheral)
        }
    }

    /// Reply format: 0xF0, the command, the measurement type, status (0 = OK).
    private func handleReply(_ reply: [UInt8], from peripheral: CBPeripheral) {
        guard reply.count >= 4, reply[0] == 0xF0 else { return }
        if reply[1] == 0x03 {
            if stopping {
                if reply[3] == 0 { streamOn = false }
                finish()
            } else if let controlPoint {
                peripheral.writeValue(startECG, for: controlPoint, type: .withResponse)
            }
        } else if reply[1] == 0x02 {
            if reply[3] == 0 {
                streamOn = true
                status = "Recording"
            } else {
                status = "The strap refused to start ECG (status \(reply[3]))"
            }
        }
    }
}
