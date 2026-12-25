import sys
from PySide6.QtWidgets import QApplication, QPushButton, QWidget, QVBoxLayout
from PySide6.QtGui import QFont
from PySide6.QtCore import Qt

app = QApplication(sys.argv)
w = QWidget()
lay = QVBoxLayout(w)

b1 = QPushButton("\uE80F  Overview")
f = QFont("Segoe Fluent Icons", 12)
f.setFamilies(["Segoe Fluent Icons", "Segoe UI"])
b1.setFont(f)
lay.addWidget(b1)

w.show()
sys.exit(app.exec())
