package bridgeforge.bytecode;

import java.io.BufferedReader;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeSet;
import java.util.jar.JarFile;
import org.objectweb.asm.ClassReader;
import org.objectweb.asm.ClassVisitor;
import org.objectweb.asm.FieldVisitor;
import org.objectweb.asm.MethodVisitor;
import org.objectweb.asm.Opcodes;

/** Inspection-only bridge: never defines, loads, or executes inspected classes. */
public final class BridgeforgeBytecode {
    private BridgeforgeBytecode() {}

    public static void main(String[] args) throws Exception {
        if (args.length != 2 || !"--inputs-file".equals(args[0])) {
            throw new IllegalArgumentException("usage: --inputs-file PATH");
        }
        List<Object> classes = new ArrayList<>();
        try (BufferedReader reader = Files.newBufferedReader(Path.of(args[1]))) {
            String raw;
            while ((raw = reader.readLine()) != null) inspect(Path.of(raw), classes);
        }
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("schema_version", 1); result.put("mode", "INSPECTION_ONLY"); result.put("classes", classes);
        java.io.PrintStream out = new java.io.PrintStream(new java.io.FileOutputStream(java.io.FileDescriptor.out), false, java.nio.charset.StandardCharsets.UTF_8);
        out.println(json(result)); out.flush();
    }

    private static void inspect(Path input, List<Object> classes) throws Exception {
        if (input.getFileName().toString().toLowerCase(java.util.Locale.ROOT).endsWith(".jar")) {
            try (JarFile jar = new JarFile(input.toFile())) {
                var entries = jar.entries();
                while (entries.hasMoreElements()) {
                    var entry = entries.nextElement();
                    if (entry.getName().endsWith(".class")) try (InputStream stream = jar.getInputStream(entry)) { classes.add(read(input + "!" + entry.getName(), stream)); }
                }
            }
        } else try (InputStream stream = Files.newInputStream(input)) { classes.add(read(input.toString(), stream)); }
    }

    /** The class as it stands, with each method's digest taken from a second look without debug data: a label stands before every
     * source line, so the digest of a method changed when its source was only laid out anew, or was compiled without -g (106.3). */
    @SuppressWarnings("unchecked") private static Map<String, Object> read(String input, InputStream stream) throws Exception {
        ClassReader reader = new ClassReader(stream);
        Map<String, Object> result = read(input, reader, ClassReader.SKIP_FRAMES);
        List<Object> details = (List<Object>) result.get("method_details");
        List<Object> plain = (List<Object>) read(input, reader, ClassReader.SKIP_FRAMES | ClassReader.SKIP_DEBUG).get("method_details");
        for (int i = 0; i < details.size(); i++) ((Map<String, Object>) details.get(i)).put("body_digest", ((Map<String, Object>) plain.get(i)).get("body_digest"));
        return result;
    }

    private static Map<String, Object> read(String input, ClassReader reader, int flags) {
        Map<String, Object> result = new LinkedHashMap<>(); result.put("input", input);
        List<Object> methods = new ArrayList<>(), details = new ArrayList<>(), fields = new ArrayList<>(), refs = new ArrayList<>(), annotations = new ArrayList<>(), inner = new ArrayList<>(), strings = new ArrayList<>();
        reader.accept(new ClassVisitor(Opcodes.ASM9) {
            @Override public void visit(int version, int access, String name, String signature, String superName, String[] interfaces) {
                result.put("class_name", name); result.put("class_file_version", version); result.put("super_name", superName); result.put("interfaces", List.of(interfaces)); result.put("access", access);
            }
            @Override public void visitSource(String source, String debug) { result.put("source_file", source); }
            @Override public void visitInnerClass(String name, String outer, String innerName, int access) { inner.add(Map.of("name", name, "outer", outer == null ? "" : outer, "inner", innerName == null ? "" : innerName)); }
            @Override public org.objectweb.asm.AnnotationVisitor visitAnnotation(String descriptor, boolean visible) { annotations.add(descriptor); return null; }
            @Override public FieldVisitor visitField(int access, String name, String descriptor, String signature, Object value) { fields.add(Map.of("name", name, "descriptor", descriptor, "access", access)); return null; }
            @Override public MethodVisitor visitMethod(int access, String name, String descriptor, String signature, String[] exceptions) {
                Map<String, Object> method = new LinkedHashMap<>(); method.put("name", name); method.put("descriptor", descriptor); method.put("access", access); method.put("native", (access & Opcodes.ACC_NATIVE) != 0);
                StringBuilder body = new StringBuilder(); Map<org.objectweb.asm.Label, Integer> labels = new HashMap<>(); TreeSet<Integer> lines = new TreeSet<>();
                List<Object> opcodes = new ArrayList<>(); method.put("instruction_count", 0); method.put("opcode_sequence", opcodes); method.put("branch_count", 0); method.put("exception_table_count", 0); methods.add(method);
                Map<String, Object> detail = new LinkedHashMap<>(); detail.put("name", name); detail.put("descriptor", descriptor); detail.put("access", access); details.add(detail);
                return new MethodVisitor(Opcodes.ASM9) {
                    private String target(org.objectweb.asm.Label label) { return "L" + labels.computeIfAbsent(label, k -> labels.size()); }
                    private void opcode(int value) { opcodes.add(value); method.put("instruction_count", ((Integer) method.get("instruction_count")) + 1); }
                    private void branch(int value) { opcode(value); method.put("branch_count", ((Integer) method.get("branch_count")) + 1); }
                    @Override public void visitInsn(int opcode) { opcode(opcode); body.append(opcode).append(';'); }
                    @Override public void visitIntInsn(int opcode, int operand) { opcode(opcode); body.append(opcode).append(' ').append(operand).append(';'); }
                    @Override public void visitVarInsn(int opcode, int variable) { opcode(opcode); body.append(opcode).append(' ').append(variable).append(';'); }
                    @Override public void visitTypeInsn(int opcode, String type) { opcode(opcode); body.append(opcode).append(' ').append(type).append(';'); refs.add(Map.of("kind", "type", "opcode", opcode, "owner", type)); }
                    @Override public void visitFieldInsn(int opcode, String owner, String target, String desc) { opcode(opcode); body.append(opcode).append(' ').append(owner).append('.').append(target).append(' ').append(desc).append(';'); refs.add(Map.of("kind", "field", "opcode", opcode, "owner", owner, "name", target, "descriptor", desc)); }
                    @Override public void visitMethodInsn(int opcode, String owner, String target, String desc, boolean itf) { opcode(opcode); body.append(opcode).append(' ').append(owner).append('.').append(target).append(' ').append(desc).append(' ').append(itf).append(';'); refs.add(Map.of("kind", "method", "opcode", opcode, "owner", owner, "name", target, "descriptor", desc)); }
                    @Override public void visitInvokeDynamicInsn(String name, String desc, org.objectweb.asm.Handle handle, Object... args) { opcode(Opcodes.INVOKEDYNAMIC); body.append("indy ").append(name).append(' ').append(desc).append(' ').append(handle).append(' ').append(java.util.Arrays.deepToString(args)).append(';'); refs.add(Map.of("kind", "invokedynamic", "name", name, "descriptor", desc, "bootstrap_owner", handle.getOwner())); }
                    @Override public void visitJumpInsn(int opcode, org.objectweb.asm.Label label) { branch(opcode); body.append(opcode).append(" L").append(labels.computeIfAbsent(label, k -> labels.size())).append(';'); }
                    @Override public void visitLabel(org.objectweb.asm.Label label) { body.append("label L").append(labels.computeIfAbsent(label, k -> labels.size())).append(';'); }
                    @Override public void visitLineNumber(int line, org.objectweb.asm.Label start) { lines.add(line); }
                    @Override public void visitLdcInsn(Object value) { opcode(Opcodes.LDC); body.append("ldc ").append(value.getClass().getSimpleName()).append(' ').append(value).append(';'); if (value instanceof String) strings.add(value); }
                    @Override public void visitIincInsn(int variable, int increment) { opcode(Opcodes.IINC); body.append("iinc ").append(variable).append(' ').append(increment).append(';'); }
                    @Override public void visitTableSwitchInsn(int min, int max, org.objectweb.asm.Label defaultLabel, org.objectweb.asm.Label... cases) { branch(Opcodes.TABLESWITCH); body.append("tableswitch ").append(min).append(' ').append(max).append(' ').append(target(defaultLabel)); for (var label : cases) body.append(',').append(target(label)); body.append(';'); }
                    @Override public void visitLookupSwitchInsn(org.objectweb.asm.Label defaultLabel, int[] keys, org.objectweb.asm.Label[] cases) { branch(Opcodes.LOOKUPSWITCH); body.append("lookupswitch ").append(java.util.Arrays.toString(keys)).append(' ').append(target(defaultLabel)); for (var label : cases) body.append(',').append(target(label)); body.append(';'); }
                    @Override public void visitMultiANewArrayInsn(String descriptor, int dimensions) { opcode(Opcodes.MULTIANEWARRAY); body.append("multianewarray ").append(descriptor).append(' ').append(dimensions).append(';'); }
                    @Override public void visitTryCatchBlock(org.objectweb.asm.Label start, org.objectweb.asm.Label end, org.objectweb.asm.Label handler, String type) { method.put("exception_table_count", ((Integer) method.get("exception_table_count")) + 1); body.append("try ").append(type).append(' ').append(target(start)).append('-').append(target(end)).append(' ').append(target(handler)).append(';'); }
                    @Override public void visitEnd() { detail.put("lines", new ArrayList<>(lines)); detail.put("body_digest", digest(body.toString())); }
                };
            }
        }, flags);
        result.put("fields", fields); result.put("methods", methods); result.put("method_details", details); result.put("references", refs); result.put("annotations", annotations); result.put("inner_classes", inner); result.put("string_constants", strings);
        return result;
    }

    /** JSON string escaping; every control character is escaped so a constant holding a tab or NUL cannot break the document. */
    private static String escape(String text) {
        StringBuilder out = new StringBuilder();
        for (char c : text.toCharArray()) {
            if (c == '\\') out.append("\\\\"); else if (c == '"') out.append("\\\""); else if (c == '\n') out.append("\\n"); else if (c == '\r') out.append("\\r");
            else if (c < 0x20) out.append(String.format("\\u%04x", (int) c)); else out.append(c);
        }
        return out.toString();
    }

    private static String digest(String text) throws RuntimeException {
        try { return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(text.getBytes(java.nio.charset.StandardCharsets.UTF_8))); } catch (java.security.NoSuchAlgorithmException exc) { throw new IllegalStateException(exc); }
    }

    @SuppressWarnings("unchecked") private static String json(Object value) {
        if (value == null) return "null"; if (value instanceof String s) return '"' + escape(s) + '"';
        if (value instanceof Number || value instanceof Boolean) return value.toString(); if (value instanceof List<?> list) { List<String> items = new ArrayList<>(); for (Object item : list) items.add(json(item)); return "[" + String.join(",", items) + "]"; }
        Map<String, Object> map = (Map<String, Object>) value; List<String> items = new ArrayList<>(); for (var entry : map.entrySet()) items.add(json(entry.getKey()) + ":" + json(entry.getValue())); return "{" + String.join(",", items) + "}";
    }
}
