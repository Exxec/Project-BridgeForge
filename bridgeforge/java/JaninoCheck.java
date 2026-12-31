import java.io.File;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;

import org.codehaus.janino.JavaSourceClassLoader;

/**
 * Compiles loose scripts the way Starsector does: Janino's JavaSourceClassLoader over source roots,
 * with the game's jars (and the mod's own jars) as the parent class loader.
 *
 * Used by probe_mod_build (live bug PRB-MISSION-02: javac accepts generics that the game's Janino
 * rejects, so a javac-only check let a Fatal-at-startup mission ship) and by compile_check for every
 * mod loose script (ROADMAP P15 item 22.1).
 *
 * args: <source roots> <class names, comma-separated> <classpath>
 *       roots and classpath are File.pathSeparator-separated. Or one argument, @FILE: those three, one on each line, in UTF-8.
 * Prints one line per class: JANINO_OK <class> when it compiled and loaded; JANINO_FAIL <class> :: <message> when Janino refused
 * it; JANINO_LOAD <class> :: <exception> when it could not be loaded for a reason that is not Janino's (a class it needs is on no
 * jar given here), which says nothing about the script. Exits 3 when any class failed, 4 when some were only not loaded.
 */
public class JaninoCheck {
    // Janino's own compile/parse/scan exceptions anywhere in the cause chain; anything else (a
    // NoClassDefFoundError, a VerifyError) is not a compile error.
    private static Throwable compileError(Throwable e) {
        for (Throwable t = e; t != null; t = t.getCause()) {
            String name = t.getClass().getName();
            if (name.startsWith("org.codehaus.commons.compiler.") || name.startsWith("org.codehaus.janino.")) {
                return t;
            }
            if (t.getCause() == t) {
                break;
            }
        }
        return null;
    }

    /**
     * Janino reads the value of a static final field of a game class by reflection, which runs that class's initializer. In the
     * game its Global.getSettings() is there; here it was null, so Adjusted-Sector's SectorGenMod, which names a field of
     * JumpPointInteractionDialogPluginImpl, had no verdict (106.3, 2026-12-29). Settings that answer nothing are enough for that.
     */
    private static void giveSettings(ClassLoader parent) {
        try {
            Class<?> api = Class.forName("com.fs.starfarer.api.SettingsAPI", false, parent);
            Object settings = Proxy.newProxyInstance(parent, new Class<?>[] {api}, new InvocationHandler() {
                public Object invoke(Object proxy, Method method, Object[] args) {
                    Class<?> type = method.getReturnType();
                    // The zero of a primitive type (an array element is born with it), null for anything else.
                    return type.isPrimitive() && type != void.class
                            ? java.lang.reflect.Array.get(java.lang.reflect.Array.newInstance(type, 1), 0) : null;
                }
            });
            Class.forName("com.fs.starfarer.api.Global", true, parent).getMethod("setSettings", api).invoke(null, settings);
        } catch (Throwable notThisCore) {
            // Without them such a script gets JANINO_LOAD, as said below; nothing else depends on this.
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length == 1 && args[0].startsWith("@")) {
            args = new String(Files.readAllBytes(new File(args[0].substring(1)).toPath()), StandardCharsets.UTF_8).split("\n", -1);
        }
        String[] parts = args[2].split(File.pathSeparator);
        URL[] urls = new URL[parts.length];
        for (int i = 0; i < parts.length; i++) {
            urls[i] = new File(parts[i]).toURI().toURL();
        }
        String[] rootNames = args[0].split(File.pathSeparator);
        File[] roots = new File[rootNames.length];
        for (int i = 0; i < rootNames.length; i++) {
            roots[i] = new File(rootNames[i]);
        }
        ClassLoader parent = new URLClassLoader(urls, JaninoCheck.class.getClassLoader());
        giveSettings(parent);
        boolean failed = false;
        boolean notLoaded = false;
        for (String className : args[1].split(",")) {
            // A fresh loader per class, so one broken script cannot mask or poison the next.
            JavaSourceClassLoader loader = new JavaSourceClassLoader(parent, roots, "UTF-8");
            try {
                loader.loadClass(className);
                System.out.println("JANINO_OK " + className);
            } catch (Throwable e) {
                Throwable cause = compileError(e);
                if (cause == null) {
                    // Until 106.3 this was "JANINO_OK (initializer not run offline)". What ends here is a class
                    // that was not found, one whose parent or interface was not, or a game class that starts only in the game.
                    System.out.println("JANINO_LOAD " + className + " :: " + oneLine(e.toString()));
                    notLoaded = true;
                    continue;
                }
                System.out.println("JANINO_FAIL " + className + " :: " + oneLine(cause.getMessage()));
                failed = true;
            }
        }
        if (failed) {
            System.exit(3);
        }
        if (notLoaded) {
            System.exit(4);
        }
    }

    private static String oneLine(String text) {
        return String.valueOf(text).replace('\r', ' ').replace('\n', ' ');
    }
}
