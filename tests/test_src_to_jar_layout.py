"""`src-to-jar`'s proof compares code, not the compiler's constant-pool layout (ROADMAP-3 item 100.24, 2026-12-19).

The RC10 queue revive's dry runs refused Tore-Up-Plenty, Gensoukyou-Daze, Neutrino Nostalgia and Polaris-Prime with "the
original source does not reproduce the jar class". Their jars were built by a Java 7 javac; JDK 25's javac (release 8)
numbers the constant pool differently, so constants past index 255 load with `ldc_w`, every later offset shifts and javap's
comment padding changes. With offsets, branch targets, `ldc_w` and padding normalised, all 16 refused classes were identical.
The samples below have the shape of that diff (FM_Gensokyo); a real change must still differ."""
from __future__ import annotations

import unittest

from bridgeforge.bytecode.src_to_jar import layout_free_javap

SHIPPED = """Compiled from "Gen.java"
public class data.world.Gen {
  public void generate(com.fs.starfarer.api.campaign.StarSystemAPI);
    Code:
       0: aload_1
       1: ldc           #12                 // String FM_planet_kirisame
       3: ldc           #14                 // float 200.0f
       5: invokeinterface #16,  3           // InterfaceMethod com/fs/starfarer/api/campaign/StarSystemAPI.addPlanet:(Ljava/lang/String;F)V
      10: iload_2
      11: ifeq          18
      14: aload_1
      15: goto          19
      18: aconst_null
      19: astore_3
      20: iload_2
      21: tableswitch   { // 0 to 1
                     0: 44
                     1: 48
               default: 49
          }
      44: aload_1
      45: goto          49
      48: aconst_null
      49: return
    Exception table:
       from    to  target type
           0    20    49   Class java/lang/RuntimeException
}
"""

# The same code from a compiler that put both constants past index 255: ldc_w (3 bytes) shifts everything after it by 2.
BUILT = """Compiled from "Gen.java"
public class data.world.Gen {
  public void generate(com.fs.starfarer.api.campaign.StarSystemAPI);
    Code:
       0: aload_1
       1: ldc_w         #301                // String FM_planet_kirisame
       4: ldc_w         #303                // float 200.0f
       7: invokeinterface #305,  3          // InterfaceMethod com/fs/starfarer/api/campaign/StarSystemAPI.addPlanet:(Ljava/lang/String;F)V
      12: iload_2
      13: ifeq          20
      16: aload_1
      17: goto          21
      20: aconst_null
      21: astore_3
      22: iload_2
      23: tableswitch   { // 0 to 1
                     0: 48
                     1: 52
               default: 53
          }
      48: aload_1
      49: goto          53
      52: aconst_null
      53: return
    Exception table:
       from    to  target type
           0    22    53   Class java/lang/RuntimeException
}
"""


class LayoutFreeJavapTests(unittest.TestCase):
    def test_a_different_constant_pool_layout_reads_as_the_same_code(self) -> None:
        self.assertEqual(layout_free_javap(SHIPPED), layout_free_javap(BUILT))

    def test_a_branch_to_another_instruction_still_differs(self) -> None:
        # ifeq now lands on `aload_1` (index 6) instead of `aconst_null`: different control flow, same byte layout.
        moved = BUILT.replace("13: ifeq          20", "13: ifeq          16")
        self.assertNotEqual(layout_free_javap(SHIPPED), layout_free_javap(moved))

    def test_a_switch_case_to_another_instruction_still_differs(self) -> None:
        moved = BUILT.replace("                     1: 52", "                     1: 48")
        self.assertNotEqual(layout_free_javap(SHIPPED), layout_free_javap(moved))

    def test_another_exception_handler_range_still_differs(self) -> None:
        moved = BUILT.replace("           0    22    53", "           0    12    53")
        self.assertNotEqual(layout_free_javap(SHIPPED), layout_free_javap(moved))

    def test_a_changed_constant_still_differs(self) -> None:
        # Tritachyon's drift: the same instructions with negated coordinates.
        changed = BUILT.replace("// float 200.0f", "// float -200.0f")
        self.assertNotEqual(layout_free_javap(SHIPPED), layout_free_javap(changed))

    def test_spacing_inside_a_string_constant_still_counts(self) -> None:
        # Padding before `//` is layout; spaces inside the constant are the constant.
        changed = BUILT.replace("// String FM_planet_kirisame", "// String FM_planet  kirisame")
        shipped = SHIPPED.replace("// String FM_planet_kirisame", "// String FM_planet kirisame")
        self.assertNotEqual(layout_free_javap(shipped), layout_free_javap(changed))

    def test_a_target_that_is_no_instruction_is_not_matched_to_one(self) -> None:
        # A branch into the middle of an instruction cannot be mapped; it must not compare equal to a valid branch.
        # Offset 18 is inside the 3-byte `goto` at 17: it stays raw rather than borrowing a neighbour's label.
        broken = BUILT.replace("13: ifeq          20", "13: ifeq          18")
        text = layout_free_javap(broken)
        self.assertNotEqual(layout_free_javap(SHIPPED), text)
        self.assertIn("ifeq ?18", text)

    def test_another_opcode_still_differs(self) -> None:
        changed = BUILT.replace("20: aconst_null", "20: aload_2")
        self.assertNotEqual(layout_free_javap(SHIPPED), layout_free_javap(changed))

    def test_the_source_file_line_is_ignored(self) -> None:
        renamed = BUILT.replace('Compiled from "Gen.java"', 'Compiled from "Other.java"')
        self.assertEqual(layout_free_javap(SHIPPED), layout_free_javap(renamed))


if __name__ == "__main__":
    unittest.main()
