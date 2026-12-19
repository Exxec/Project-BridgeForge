package bridgeforge.bytecode;

import java.nio.file.Files;
import java.nio.file.Path;
import org.objectweb.asm.ClassReader;
import org.objectweb.asm.ClassVisitor;
import org.objectweb.asm.ClassWriter;
import org.objectweb.asm.MethodVisitor;
import org.objectweb.asm.Opcodes;

/**
 * One exact symbolic substitution. `rename-method-call` is `remap-method-reference` with a fresh constant pool, so the old
 * Methodref is gone (BaseSalvageSpecial.setExtraSalvage -> addExtraSalvage, ROADMAP-3 100.22).
 * It does not add instructions or compute frames, except `append-constant-argument`:
 * a call whose target gained one trailing parameter gets `null` (a reference) or `false` (a boolean) pushed right before
 * it and the new descriptor (0.98.5a-RC3's ShipAIConfig(ShipAPI) and ShipAPI.isBeingIgnored(boolean), 2026-11-15). The
 * push sits between the last argument and the call, never at a branch target, so stack map frames stay valid; max stack
 * is recomputed (COMPUTE_MAXS needs no class hierarchy).
 * The appended value may also be `getter:NAME:()I:K`, for a no-argument call that gained one int: the receiver, on top of
 * the stack, is duplicated, NAME is called on it and K added (DUP, INVOKE NAME, push K, IADD). 0.98.5a-RC7's
 * PersonBountyEventData.reportSuccess(int completedLevel) gets getLevel() + 1, which counts one success as RC8's
 * reportSuccess() did (ROADMAP-3 95.14).
 * Several values may be appended, comma-separated, each `null` or `false` (ROADMAP-3 100.22). The first may instead be
 * `static:OWNER:NAME:(T)R`: the call's last argument, a reference T on top of the stack, is duplicated and passed to that
 * static method, whose R result is appended (Misc.getOfficerSalary(p) -> (p, Misc.isMercenary(p), false, false), RC8's own
 * formula). DUP of a one-slot reference and a static call keep the stack map frames valid.
 * `relink-return-type` (ROADMAP-3 100.23): a call whose game method changed only its return type, from void to a value
 * (RC10's TooltipMakerAPI.addImageWithText(F)V -> (F)Lcom/fs/starfarer/api/ui/UIPanelAPI;, javap of RC10's
 * starfarer.api.jar, 2026-12-19), calls the new descriptor and drops the value right after it: POP, or POP2 for a long or
 * double. Owner, name and parameters stay; anything else is refused. Frames are not recomputed (COMPUTE_FRAMES needs the
 * game's class hierarchy, which this helper does not have) because none changes: the invoke plus the pop leave the stack
 * exactly as the old void invoke did, and ASM visits any label (with its frame) that follows the call after the pop, so
 * the pop is never a branch target and every recorded frame still describes its instruction. A try range that ends right
 * after the call now also covers the pop, which cannot throw. COMPUTE_MAXS covers the extra slot.
 */
public final class BridgeforgeBytecodeRewrite {
    public static void main(String[] a) throws Exception {
        if (a.length != 11) throw new IllegalArgumentException("expected input output action owner name desc opcode newOwner newName newDesc expected");
        Path input=Path.of(a[0]), output=Path.of(a[1]); String action=a[2], owner=a[3], name=a[4], desc=a[5], newOwner=a[7], newName=a[8], newDesc=a[9]; int opcode=Integer.parseInt(a[6]), expected=Integer.parseInt(a[10]);
        boolean append="append-constant-argument".equals(action), rename="rename-method-call".equals(action), relink="relink-return-type".equals(action);
        if (expected < 1) throw new IllegalArgumentException("non-positive expectations are forbidden");
        final String[] getter=newName.startsWith("getter:") ? newName.split(":", -1) : null;
        if (append) {
            int close=desc.indexOf(')'); String added=close < 0 ? "" : newDesc.substring(close, Math.max(close, newDesc.indexOf(')')));
            boolean shape=close > 0 && newOwner.equals(owner) && newDesc.startsWith(desc.substring(0, close)) && newDesc.endsWith(desc.substring(close));
            boolean kind=(getter == null && appendedKinds(newName, added, desc.substring(0, close))) || (getter != null && getter.length == 4 && close == 1 && "I".equals(added) && "()I".equals(getter[2]) && !getter[1].isEmpty()
                    && getter[3].matches("-?\\d{1,3}") && (opcode == Opcodes.INVOKEVIRTUAL || opcode == Opcodes.INVOKEINTERFACE));
            if (!shape || !kind) throw new IllegalArgumentException("append-constant-argument adds trailing null (reference) and false (boolean) parameters, optionally led by a static call on the last argument, or an int from a getter on the receiver of a no-argument instance call");
        } else if (relink) {
            if (!relinkShape(owner, name, desc, newOwner, newName, newDesc)) throw new IllegalArgumentException("relink-return-type keeps the owner, name and parameters and changes a void return to a value");
        } else if (!newDesc.equals(desc)) throw new IllegalArgumentException("descriptor changes are forbidden");
        if (rename && (!newOwner.equals(owner) || newName.isEmpty() || newName.equals(name))) throw new IllegalArgumentException("rename-method-call keeps the owner and descriptor and changes the name");
        ClassReader reader=new ClassReader(Files.readAllBytes(input)); ClassWriter writer=append || rename || relink ? new ClassWriter(ClassWriter.COMPUTE_MAXS) : new ClassWriter(reader, 0); int[] count={0};
        // append, rename and relink build a fresh constant pool: a copied one keeps the old Methodref, which linkage checks read
        reader.accept(new ClassVisitor(Opcodes.ASM9, writer) {
            @Override public MethodVisitor visitMethod(int access,String method,String descriptor,String signature,String[] exceptions) {
                MethodVisitor base=super.visitMethod(access,method,descriptor,signature,exceptions);
                return new MethodVisitor(Opcodes.ASM9,base) {
                    @Override public void visitMethodInsn(int op,String o,String n,String d,boolean itf) {
                        if (append&&op==opcode&&o.equals(owner)&&n.equals(name)&&d.equals(desc)) {
                            count[0]++;
                            if (getter != null) {  // receiver on top: DUP, call the getter on the copy, add K
                                super.visitInsn(Opcodes.DUP); super.visitMethodInsn(op,o,getter[1],getter[2],itf);
                                super.visitIntInsn(Opcodes.BIPUSH, Integer.parseInt(getter[3])); super.visitInsn(Opcodes.IADD);
                            } else for (String value : newName.split(",", -1)) {
                                if (value.startsWith("static:")) {  // last argument on top: DUP, pass the copy to the static method
                                    String[] s=value.split(":", -1); super.visitInsn(Opcodes.DUP); super.visitMethodInsn(Opcodes.INVOKESTATIC,s[1],s[2],s[3],false);
                                } else super.visitInsn("null".equals(value) ? Opcodes.ACONST_NULL : Opcodes.ICONST_0);
                            }
                            super.visitMethodInsn(op,o,n,newDesc,itf); return;
                        }
                        if (relink&&isInvoke(op)&&o.equals(owner)&&n.equals(name)&&d.equals(desc)) {
                            count[0]++; super.visitMethodInsn(op,o,n,newDesc,itf);
                            char returned=newDesc.charAt(newDesc.indexOf(')') + 1);
                            super.visitInsn(returned == 'J' || returned == 'D' ? Opcodes.POP2 : Opcodes.POP); return;
                        }
                        if (("remap-method-reference".equals(action)||rename)&&op==opcode&&o.equals(owner)&&n.equals(name)&&d.equals(desc)) { count[0]++; super.visitMethodInsn(op,newOwner,newName,d,itf); } else super.visitMethodInsn(op,o,n,d,itf); }
                    @Override public void visitFieldInsn(int op,String o,String n,String d) { if ("remap-field-reference".equals(action)&&op==opcode&&o.equals(owner)&&n.equals(name)&&d.equals(desc)) { count[0]++; super.visitFieldInsn(op,newOwner,newName,d); } else super.visitFieldInsn(op,o,n,d); }
                    @Override public void visitTypeInsn(int op,String type) { if ("remap-class-reference".equals(action)&&op==opcode&&type.equals(owner)) { count[0]++; super.visitTypeInsn(op,newOwner); } else super.visitTypeInsn(op,type); }
                };
            }
        }, 0);
        if (count[0] != expected) throw new IllegalStateException("expected " + expected + " match(es), found " + count[0]);
        Files.write(output, writer.toByteArray()); System.out.println(count[0]);
    }

    /** Same owner, name and parameters; the old return void, the new one a value. */
    static boolean relinkShape(String owner, String name, String desc, String newOwner, String newName, String newDesc) {
        int close=desc.indexOf(')'), newClose=newDesc.indexOf(')');
        return close > 0 && newClose == close && newOwner.equals(owner) && newName.equals(name) && !name.startsWith("<")
                && desc.substring(0, close).equals(newDesc.substring(0, close)) && "V".equals(desc.substring(close + 1))
                && newDesc.length() > close + 1 && !"V".equals(newDesc.substring(close + 1));
    }

    static boolean isInvoke(int op) {
        return op == Opcodes.INVOKEVIRTUAL || op == Opcodes.INVOKEINTERFACE || op == Opcodes.INVOKESTATIC || op == Opcodes.INVOKESPECIAL;
    }

    /** Each comma-separated value matches the next added parameter type: null a reference, false a boolean, and a leading
     * static:OWNER:NAME:(T)R takes the call's last parameter T (a one-slot reference) and gives R. */
    static boolean appendedKinds(String values, String added, String oldParams) {
        String[] parts=values.split(",", -1); int at=0;
        for (int i=0; i < parts.length; i++) {
            String value=parts[i], type=nextType(added, at);
            if (type == null) return false;
            if ("null".equals(value)) { if (!type.startsWith("L")) return false; }
            else if ("false".equals(value)) { if (!"Z".equals(type)) return false; }
            else if (i == 0 && value.startsWith("static:")) {
                String[] s=value.split(":", -1); String last=lastType(oldParams);
                if (s.length != 4 || s[1].isEmpty() || s[2].isEmpty() || last == null || !last.startsWith("L") || !s[3].equals("(" + last + ")" + type)) return false;
            } else return false;
            at += type.length();
        }
        return at == added.length() && at > 0;
    }

    static String nextType(String types, int at) {
        if (at >= types.length()) return null;
        int end=at; while (end < types.length() && types.charAt(end) == '[') end++;
        if (end >= types.length()) return null;
        if (types.charAt(end) == 'L') { int semi=types.indexOf(';', end); return semi < 0 ? null : types.substring(at, semi + 1); }
        return types.substring(at, end + 1);
    }

    static String lastType(String params) {  // params is "(..." without ')'
        String last=null; int at=1;
        for (String type=nextType(params, at); type != null; type=nextType(params, at)) { last=type; at += type.length(); }
        return last;
    }
}
