import torch
import sys, os, ctypes
import cv2, mss, math, random
import numpy as np
import mediapipe as mp
from PyQt5.QtWidgets import QApplication, QWidget, QLabel, QPushButton, QHBoxLayout, QVBoxLayout, QFrame
from PyQt5.QtCore import Qt, QTimer, pyqtSignal, QSize
from PyQt5.QtGui import QPixmap, QIcon
from ultralytics import YOLO

# DPI 설정
try: ctypes.windll.user32.SetProcessDPIAware()
except: pass

# ---------------------------------------------------------
# 🛠️ 유틸리티 함수 (중복 제거용)
# ---------------------------------------------------------
def resource_path(relative_path):
    """PyInstaller 패키징 시 리소스 경로 문제 해결"""
    try: base_path = sys._MEIPASS
    except: base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, relative_path)

def load_pixmap(filename, w=None, h=None, color=Qt.transparent):
    """이미지 안전하게 불러오기"""
    path = resource_path(filename)
    pix = QPixmap(path)
    if pix.isNull():
        if w and h:
            pix = QPixmap(w, h)
            pix.fill(color)
    return pix

# ---------------------------------------------------------
# 📢 1. 인트로 오버레이 (3초 안내)
# ---------------------------------------------------------
class IntroOverlay(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)

        layout = QVBoxLayout()
        self.label = QLabel("1. Select your eyes.\n2. Click [ X ] to quit.")
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setStyleSheet("""
            QLabel {
                color: white; font-family: 'Arial'; font-size: 32px; font-weight: bold;
                background-color: rgba(0, 0, 0, 180); border-radius: 20px; padding: 30px;
            }
        """)
        layout.addWidget(self.label)
        self.setLayout(layout)
        
        self.adjustSize()
        geo = QApplication.desktop().screenGeometry()
        self.move((geo.width() - self.width()) // 2, (geo.height() - self.height()) // 2)
        QTimer.singleShot(3000, self.close) # 5초 후 종료

# ---------------------------------------------------------
# 🖼️ 2. 로고 오버레이 (숨쉬는 애니메이션)
# ---------------------------------------------------------
class LogoOverlay(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)

        # 이미지 로드 (450px 너비, 부드러운 변환)
        self.pixmap = load_pixmap("logo.png", 450, 65)
        if not self.pixmap.isNull():
            self.pixmap = self.pixmap.scaledToWidth(450, Qt.SmoothTransformation)

        self.label = QLabel(self)
        self.label.setPixmap(self.pixmap)
        self.label.setScaledContents(True)
        
        w, h = self.pixmap.width(), self.pixmap.height()
        self.resize(w, h); self.label.resize(w, h)

        # 위치 지정 (패널 위 2px)
        geo = QApplication.desktop().screenGeometry()
        self.move((geo.width() - w) // 2, geo.height() - 120 - h + 3)

        # 애니메이션 변수
        self.opacity, self.fade_step, self.fade_dir = 1.0, 0.015, -1
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.animate)
        self.timer.start(50)

    def animate(self):
        self.opacity += self.fade_step * self.fade_dir
        if self.opacity >= 1.0: self.opacity, self.fade_dir = 1.0, -1
        elif self.opacity <= 0.0: self.opacity, self.fade_dir = 0.0, 1
        self.setWindowOpacity(self.opacity)

# ---------------------------------------------------------
# 🎛️ 3. 컨트롤 패널 (버튼 및 종료 기능)
# ---------------------------------------------------------
class ControlPanel(QWidget):
    mode_changed = pyqtSignal(object) 
    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        
        layout = QHBoxLayout()
        frame = QFrame()
        frame.setStyleSheet("background-color: rgba(19, 255, 0, 230); border: 1px solid #000000; border-radius: 15px;")
        layout.addWidget(frame)
        self.setLayout(layout)
        fl = QHBoxLayout(frame)

        # 버튼 공통 스타일
        btn_style = """
            QPushButton { background-color: transparent; border: 1px solid white; border-radius: 10px; }
            QPushButton:hover { background-color: rgba(255, 255, 255, 50); }
            QPushButton:pressed { background-color: rgba(255, 255, 255, 100); }
        """

        # 모드 버튼 (1~6)
        for i in range(6):
            btn = QPushButton()
            btn.setFixedSize(60, 40)
            icon_path = resource_path(f"button{i+1}.png")
            
            if os.path.exists(icon_path):
                btn.setIcon(QIcon(icon_path))
                btn.setIconSize(QSize(60, 40))
            else:
                btn.setText(str(i+1) if i < 5 else "R")
            
            btn.setStyleSheet(btn_style)
            val = 'RANDOM' if i == 5 else i + 1
            btn.clicked.connect(lambda _, v=val: self.mode_changed.emit(v))
            fl.addWidget(btn)

        # 종료 버튼 (X)
        btn_exit = QPushButton("X")
        btn_exit.setFixedSize(40, 40)
        btn_exit.setStyleSheet("""
            QPushButton { background: transparent; color: white; font-weight: bold; border: 1px solid white; border-radius: 10px; font-size: 16px; }
            QPushButton:hover { background: rgba(255, 0, 0, 180); border: 1px solid #ff0000; }
        """)
        btn_exit.clicked.connect(QApplication.instance().quit)
        fl.addWidget(btn_exit)

        geo = QApplication.desktop().screenGeometry()
        self.setGeometry((geo.width()-560)//2, geo.height()-120, 560, 80)

# ---------------------------------------------------------
# ✨ 4. 메인 반짝이 오버레이 (로직 통합)
# ---------------------------------------------------------
class SparkleOverlay(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        
        self.sct = mss.mss()
        self.mon = self.sct.monitors[1]
        self.setGeometry(self.mon['left'], self.mon['top'], self.mon['width'], self.mon['height'])
        
        # 설정값
        self.size_mul, self.eye_spacing, self.cur_mode, self.max_faces = 0.75, 0.98, 1, 50
        
        # 에셋 로드
        self.assets = {}
        for i in range(1, 6):
            self.assets[i] = (
                load_pixmap(f"sparkle{i}_left.png", 50, 50, Qt.red),
                load_pixmap(f"sparkle{i}_right.png", 50, 50, Qt.blue)
            )
        self.shuffle_map()

        # AI 모델
        try: self.yolo = YOLO(resource_path('yolov8n-pose.pt'))
        except: self.yolo = YOLO('yolov8n-pose.pt')
        self.mp_mesh = mp.solutions.face_mesh.FaceMesh(max_num_faces=30, refine_landmarks=True, min_detection_confidence=0.3)

        # 라벨 풀 생성
        self.labels = []
        self.timers = [0] * self.max_faces
        for _ in range(self.max_faces):
            l, r = QLabel(self), QLabel(self)
            l.setScaledContents(True); l.hide(); r.setScaledContents(True); r.hide()
            self.labels.append((l, r))

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_loop)
        self.timer.start(50)

    def shuffle_map(self):
        base = list(range(1, 6)) * (self.max_faces // 5 + 1)
        random.shuffle(base)
        self.rand_map = base[:self.max_faces]

    def set_mode(self, mode):
        self.cur_mode = mode
        if mode == 'RANDOM': self.shuffle_map()

    def process_face(self, idx, px1, py1, px2, py2):
        if idx >= self.max_faces: return
        
        d_num = self.rand_map[idx] if self.cur_mode == 'RANDOM' else self.cur_mode
        img_l, img_r = self.assets[d_num]
        lbl_l, lbl_r = self.labels[idx]
        
        if lbl_l.pixmap() is None or lbl_l.pixmap().cacheKey() != img_l.cacheKey():
            lbl_l.setPixmap(img_l); lbl_r.setPixmap(img_r)

        # 좌표 정렬 및 계산
        if px1 > px2: px1, py1, px2, py2 = px2, py2, px1, py1
        
        dist = math.sqrt((px1-px2)**2 + (py1-py2)**2)
        
        # 크기 조절 (4,5번은 0.85배)
        mul = self.size_mul * 0.85 if d_num in [4, 5] else self.size_mul
        w_tgt = max(20, int(dist * mul))
        
        # 비율 유지
        orig_w, orig_h = img_l.width(), img_l.height()
        ratio = orig_h / orig_w if orig_w > 0 else 1.0
        h_tgt = int(w_tgt * ratio)

        # 간격 조절
        cx, cy = (px1+px2)/2, (py1+py2)/2
        lx = int(cx + (px1-cx) * self.eye_spacing)
        ly = int(cy + (py1-cy) * self.eye_spacing)
        rx = int(cx + (px2-cx) * self.eye_spacing)
        ry = int(cy + (py2-cy) * self.eye_spacing)

        # 4,5번 위치 보정
        y_fix = int(h_tgt * 0.15) if d_num in [4, 5] else 0
        
        off_x, off_y = w_tgt//2, h_tgt//2
        lbl_l.resize(w_tgt, h_tgt); lbl_l.move(lx - off_x, ly - off_y + y_fix)
        lbl_r.resize(w_tgt, h_tgt); lbl_r.move(rx - off_x, ry - off_y + y_fix)
        self.timers[idx] = 20

    def update_loop(self):
        raw = self.sct.grab(self.mon)
        img = np.array(raw)
        rgb = cv2.cvtColor(img, cv2.COLOR_BGRA2RGB)
        h, w, _ = img.shape
        used, mp_eyes = 0, []

        # MediaPipe
        res = self.mp_mesh.process(rgb)
        if res.multi_face_landmarks:
            for face in res.multi_face_landmarks:
                p1, p2 = face.landmark[468], face.landmark[473]
                x1, y1 = int(p1.x * w), int(p1.y * h)
                x2, y2 = int(p2.x * w), int(p2.y * h)
                mp_eyes.extend([(x1, y1), (x2, y2)])
                self.process_face(used, x1, y1, x2, y2)
                used += 1

        # YOLO
        yolo_res = self.yolo(cv2.cvtColor(img, cv2.COLOR_BGRA2BGR), classes=[0], verbose=False, conf=0.5)
        for r in yolo_res:
            if r.keypoints is None: continue
            for kpt in r.keypoints.data.cpu().numpy():
                e1, e2 = kpt[1], kpt[2]
                if e1[2] < 0.5 or e2[2] < 0.5: continue
                x1, y1, x2, y2 = int(e1[0]), int(e1[1]), int(e2[0]), int(e2[1])
                
                # 중복 제거
                if any(abs(mx-x1)<20 and abs(my-y1)<20 for mx, my in mp_eyes): continue
                if any(abs(mx-x2)<20 and abs(my-y2)<20 for mx, my in mp_eyes): continue

                self.process_face(used, x1, y1, x2, y2)
                used += 1

        # 수명 관리
        for i in range(self.max_faces):
            l, r = self.labels[i]
            if self.timers[i] > 0:
                l.show(); r.show()
                if i >= used: self.timers[i] -= 1
            else: l.hide(); r.hide()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    overlay = SparkleOverlay()
    panel = ControlPanel()
    logo = LogoOverlay()
    intro = IntroOverlay()

    panel.mode_changed.connect(overlay.set_mode)
    
    overlay.show(); panel.show(); logo.show(); intro.show()
    sys.exit(app.exec_())