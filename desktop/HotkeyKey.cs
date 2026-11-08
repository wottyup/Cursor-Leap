namespace CursorLeap.Desktop;

internal static class HotkeyKey
{
    // Num Lock off makes the keypad report navigation VKs. Extended keys are
    // the separate navigation cluster and must remain distinct.
    internal static int Normalize(int vk, int scan, bool extended)
    {
        if (extended || !(vk == 0x0c || vk >= 0x21 && vk <= 0x28 || vk == 0x2d || vk == 0x2e)) return vk;
        return scan switch
        {
            0x52 => 0x60, 0x4f => 0x61, 0x50 => 0x62, 0x51 => 0x63, 0x4b => 0x64,
            0x4c => 0x65, 0x4d => 0x66, 0x47 => 0x67, 0x48 => 0x68, 0x49 => 0x69,
            0x53 => 0x6e, _ => vk
        };
    }
}
