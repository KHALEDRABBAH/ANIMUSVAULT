import sys
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QApplication

class ThemeTokens:
    # ANIMUSVAULT charcoal and crimson foundation
    COLOR_BG = "#101114"
    COLOR_SURFACE = "#191A1E"
    COLOR_ELEVATED = "#28292E"
    COLOR_BORDER = "#3B3C42"
    
    COLOR_TEXT = "#F3F1ED"
    COLOR_TEXT_SEC = "#C4C3C1"
    
    COLOR_ACCENT = "#A51F2C"      # primary brand action
    COLOR_SUCCESS = "#3A9D68"     # verified/completed
    COLOR_WARNING = "#C58D2B"     # retrying/auth
    COLOR_DANGER = "#F04A54"      # failed
    COLOR_INFO = "#E23843"        # probing/refreshing
    
    # Spacing Scale
    SPACING_XS = 4
    SPACING_SM = 8
    SPACING_MD = 16
    SPACING_LG = 24
    SPACING_XL = 32
    
    # Typography
    @staticmethod
    def font(size: int, weight: QFont.Weight = QFont.Normal, monospace: bool = False) -> QFont:
        f = QFont("Consolas" if monospace else "Segoe UI Variable Display" if sys.platform == "win32" else "Inter")
        f.setPixelSize(size)
        f.setWeight(weight)
        return f

    @staticmethod
    def display_font() -> QFont: return ThemeTokens.font(28, QFont.Bold)

    @staticmethod
    def title_font() -> QFont: return ThemeTokens.font(18, QFont.DemiBold)

    @staticmethod
    def section_font() -> QFont: return ThemeTokens.font(14, QFont.DemiBold)

    @staticmethod
    def body_font() -> QFont: return ThemeTokens.font(13)
    
    @staticmethod
    def body_semibold_font() -> QFont: return ThemeTokens.font(13, QFont.SemiBold)

    @staticmethod
    def caption_font() -> QFont: return ThemeTokens.font(11)
    
    @staticmethod
    def caption_semibold_font() -> QFont: return ThemeTokens.font(11, QFont.SemiBold)
    
    @staticmethod
    def mono_font() -> QFont: return ThemeTokens.font(12, QFont.Normal, True)

    @staticmethod
    def mono_font() -> QFont: return ThemeTokens.font(12, QFont.Normal, True)
