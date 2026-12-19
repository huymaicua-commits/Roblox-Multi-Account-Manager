"""Cyber-Black Neon Gaming visual theme for Roblox Multi-Account Manager."""

COLORS = {
    # True pitch-black & deep obsidian surfaces
    "bg_root": "#05060A",
    "bg_surface": "#0A0D16",
    "bg_card": "#0E1320",
    "bg_card_hover": "#151D30",
    "bg_input": "#070911",
    # Crisp Neon Borders
    "border": "#1E3A5F",
    "border_neon_cyan": "#00E5FF",
    "border_neon_purple": "#B517FF",
    "border_neon_green": "#00FF9D",
    "border_neon_pink": "#FF2A85",
    # High-contrast text
    "text_primary": "#F8FAFC",
    "text_secondary": "#A5B4FC",
    "text_muted": "#64748B",
    # Neon Accents
    "primary": "#00B4FF",
    "primary_hover": "#00E5FF",
    "success": "#00E676",
    "success_hover": "#00FF9D",
    "success_bg": "#04291A",
    "warning": "#FFB800",
    "warning_hover": "#FFD000",
    "warning_bg": "#2B1902",
    "danger": "#FF2A6D",
    "danger_hover": "#FF4D88",
    "danger_bg": "#2E0716",
    "purple": "#A855F7",
    "purple_hover": "#C084FC",
    "neutral_btn": "#162036",
    "neutral_btn_hover": "#223254",
}

NEON_CYCLE_COLORS = [
    "#00E5FF",
    "#00B4FF",
    "#6366F1",
    "#A855F7",
    "#FF2A85",
    "#00FF9D",
]


def neon_btn(variant: str = "cyan") -> dict:
    """Returns compact Cyber-Neon button kwargs (dark fill + glowing neon border)."""
    presets = {
        "cyan": {
            "fg_color": "#062038",
            "hover_color": "#0A3A63",
            "border_color": "#00E5FF",
            "border_width": 1,
            "text_color": "#E0F7FF",
            "corner_radius": 8,
        },
        "green": {
            "fg_color": "#052E1E",
            "hover_color": "#094D33",
            "border_color": "#00FF9D",
            "border_width": 1,
            "text_color": "#D1FAE5",
            "corner_radius": 8,
        },
        "purple": {
            "fg_color": "#1C0B36",
            "hover_color": "#341466",
            "border_color": "#C084FC",
            "border_width": 1,
            "text_color": "#F3E8FF",
            "corner_radius": 8,
        },
        "amber": {
            "fg_color": "#291A02",
            "hover_color": "#452D04",
            "border_color": "#FFB800",
            "border_width": 1,
            "text_color": "#FEF3C7",
            "corner_radius": 8,
        },
        "danger": {
            "fg_color": "#2D0816",
            "hover_color": "#520E28",
            "border_color": "#FF2A6D",
            "border_width": 1,
            "text_color": "#FFE4EC",
            "corner_radius": 8,
        },
        "ghost": {
            "fg_color": "#101726",
            "hover_color": "#1B2842",
            "border_color": "#294066",
            "border_width": 1,
            "text_color": "#CBD5E1",
            "corner_radius": 8,
        },
    }
    return dict(presets.get(variant, presets["cyan"]))


FONT_FAMILY = "Segoe UI"
