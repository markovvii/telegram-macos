import Foundation

let args = CommandLine.arguments
guard args.count == 6, Array(args[1...3]) == ["-convert", "binary1", "-o"] else { exit(2) }
let source = try Data(contentsOf: URL(fileURLWithPath: args[5]))
let contents = try PropertyListSerialization.propertyList(from: source, options: [], format: nil)
guard let strings = contents as? [String: String], strings.count > 1000 else { exit(3) }
let data = try PropertyListSerialization.data(fromPropertyList: strings, format: .binary, options: 0)
try data.write(to: URL(fileURLWithPath: args[4]))
