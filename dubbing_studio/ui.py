from __future__ import annotations

import html
import logging
from pathlib import Path
import shutil
import sys

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer, QUrl, QThread, Signal
from PySide6.QtGui import QColor, QFont, QTextDocument
from PySide6.QtMultimedia import (
    QAudioInput,
    QAudioOutput,
    QMediaCaptureSession,
    QMediaDevices,
    QMediaFormat,
    QMediaPlayer,
    QMediaRecorder,
)
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QProgressBar,
    QScrollArea,
    QSlider,
    QSplitter,
    QSizePolicy,
    QStackedWidget,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .exporter import QUALITY_BITRATES, export_group, export_groups, find_ffmpeg
from .models import Group, Line, ProjectState, ordered_lines, take_key
from .scripts import format_time, parse_exact, parse_simple, parse_srt
from .storage import ProjectStore

LOGGER = logging.getLogger(__name__)
VERSION_NAMES = {
    "full": "完全消音",
    "partial": "部分消音（留音效）",
    "original": "原声版",
}

COLORS = {
    "background": "#f5f6f8",
    "card": "#ffffff",
    "ink": "#1f2328",
    "muted": "#6b7280",
    "line": "#e5e7eb",
    "brand": "#2563eb",
    "brand_soft": "#eff6ff",
    "record": "#dc2626",
    "success": "#059669",
}


class VideoPreview(QWidget):
    def __init__(self, video_widget: QVideoWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("videoPreview")
        size_policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        size_policy.setHeightForWidth(True)
        self.setSizePolicy(size_policy)
        self.video_widget = video_widget
        self.stack = QStackedWidget(self)
        self.stack.setObjectName("videoStack")
        self.stack.addWidget(video_widget)

        placeholder = QFrame()
        placeholder.setObjectName("videoPlaceholder")
        placeholder_layout = QVBoxLayout(placeholder)
        placeholder_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon = QLabel("▶")
        icon.setObjectName("videoPlaceholderIcon")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel("还没有视频")
        title.setObjectName("videoPlaceholderTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint = QLabel("上传视频后开始预览和配音")
        hint.setObjectName("videoPlaceholderHint")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder_layout.addWidget(icon)
        placeholder_layout.addSpacing(8)
        placeholder_layout.addWidget(title)
        placeholder_layout.addWidget(hint)
        self.stack.addWidget(placeholder)
        self.stack.setCurrentWidget(placeholder)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack)

    def set_video_loaded(self, loaded: bool) -> None:
        self.stack.setCurrentWidget(
            self.video_widget if loaded else self.stack.widget(1)
        )

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return round(width * 9 / 16)

    def sizeHint(self) -> QSize:
        return QSize(640, 360)

    def minimumSizeHint(self) -> QSize:
        return QSize(320, 180)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        height = max(180, self.heightForWidth(event.size().width()))
        if self.minimumHeight() != height:
            self.setMinimumHeight(height)


class ExportWorker(QThread):
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        ffmpeg: str,
        video: str,
        groups: list[tuple[str, list[tuple[str, float]]]],
        output: str,
        bitrate: str,
        gain: float,
    ) -> None:
        super().__init__()
        self.ffmpeg = ffmpeg
        self.video = video
        self.groups = groups
        self.output = output
        self.bitrate = bitrate
        self.gain = gain

    def run(self) -> None:
        try:
            if len(self.groups) == 1:
                export_group(
                    self.ffmpeg,
                    self.video,
                    self.groups[0][1],
                    self.output,
                    self.bitrate,
                    self.gain,
                )
            else:
                export_groups(
                    self.ffmpeg,
                    self.video,
                    self.groups,
                    self.output,
                    self.bitrate,
                    self.gain,
                )
            self.succeeded.emit(self.output)
        except Exception as error:
            LOGGER.exception("Video export failed")
            self.failed.emit(str(error))


class ScriptPasteDialog(QDialog):
    def __init__(self, duration: float, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("粘贴台本")
        self.resize(760, 500)
        self.duration = duration
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.editors: dict[str, QPlainTextEdit] = {}
        for key, title, placeholder in (
            ("srt", "SRT / VTT", "粘贴带时间码的字幕内容"),
            ("simple", "每行一句", "角色: 英文台词\n角色: 下一句台词"),
            ("exact", "精确到秒", "开始秒数 | 角色 | 英文台词"),
        ):
            editor = QPlainTextEdit()
            editor.setPlaceholderText(placeholder)
            self.editors[key] = editor
            self.tabs.addTab(editor, title)
        layout.addWidget(self.tabs)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def parsed_lines(self) -> list[Line]:
        key = ("srt", "simple", "exact")[self.tabs.currentIndex()]
        text = self.editors[key].toPlainText()
        if key == "srt":
            return parse_srt(text)
        if key == "simple":
            return parse_simple(text, self.duration)
        return parse_exact(text)


class ScriptEditDialog(QDialog):
    def __init__(self, lines: list[Line], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("编辑台本")
        self.resize(900, 560)
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["开始（秒）", "结束（秒）", "角色", "台词"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.SelectedClicked
        )
        layout.addWidget(self.table)
        row = QHBoxLayout()
        add_button = QPushButton("添加一句")
        delete_button = QPushButton("删除选中")
        add_button.clicked.connect(self._add_row)
        delete_button.clicked.connect(self._delete_rows)
        row.addWidget(add_button)
        row.addWidget(delete_button)
        row.addStretch(1)
        layout.addLayout(row)
        for line in lines:
            self._add_row((line.start, line.end, line.speaker, line.text))
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _add_row(self, values: tuple[object, ...] | None = None) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        values = values or ("0", "4", "", "")
        for column, value in enumerate(values):
            self.table.setItem(row, column, QTableWidgetItem(str(value)))

    def _delete_rows(self) -> None:
        selected = sorted({item.row() for item in self.table.selectedItems()}, reverse=True)
        for row in selected:
            self.table.removeRow(row)

    def parsed_lines(self) -> list[Line]:
        result = []
        for row in range(self.table.rowCount()):
            values = [
                (self.table.item(row, column).text() if self.table.item(row, column) else "").strip()
                for column in range(4)
            ]
            if not any(values):
                continue
            try:
                start, end = float(values[0]), float(values[1])
            except ValueError as error:
                raise ValueError(f"第 {row + 1} 行时间必须是数字") from error
            result.append(Line.from_dict({
                "id": "",
                "start": start,
                "end": end,
                "speaker": values[2],
                "text": values[3],
            }))
        if not result:
            raise ValueError("台本不能为空")
        return result


class MainWindow(QMainWindow):
    def __init__(self, store: ProjectStore | None = None) -> None:
        super().__init__()
        self.store = store or ProjectStore()
        try:
            self.state = self.store.load()
        except RuntimeError as error:
            QMessageBox.warning(None, "读取项目失败", f"{error}\n将以空白项目启动。")
            self.state = ProjectState()
        self._recording = False
        self._record_key: str | None = None
        self._closing_after_recording = False
        self._export_worker: ExportWorker | None = None
        self._ffmpeg = find_ffmpeg()
        self._build_media()
        self._build_ui()
        self._restore_controls()
        self._render_lines()
        self._render_takes()
        self._update_version_note()
        self._update_progress(0)
        if not self._ffmpeg:
            self.statusBar().showMessage("未检测到 FFmpeg；视频预览和录音可用，导出前需配置 FFmpeg。")

    def _build_media(self) -> None:
        self.player = QMediaPlayer(self)
        self.video_audio = QAudioOutput(self)
        self.player.setAudioOutput(self.video_audio)
        self.video_widget = QVideoWidget(self)
        self.player.setVideoOutput(self.video_widget)
        self.player.positionChanged.connect(self._update_progress)
        self.player.durationChanged.connect(self._duration_changed)
        self.player.playbackStateChanged.connect(self._playback_changed)
        self.player.mediaStatusChanged.connect(self._media_status_changed)
        self.player.errorOccurred.connect(
            lambda _error, message: self.statusBar().showMessage(f"视频播放错误：{message}", 8000)
        )

        self.take_player = QMediaPlayer(self)
        self.take_audio = QAudioOutput(self)
        self.take_player.setAudioOutput(self.take_audio)
        self.take_player.errorOccurred.connect(
            lambda _error, message: self.statusBar().showMessage(f"录音试听失败：{message}", 8000)
        )

        self.capture_session = QMediaCaptureSession(self)
        self.audio_input = QAudioInput(QMediaDevices.defaultAudioInput(), self)
        self.recorder = QMediaRecorder(self)
        self.capture_session.setAudioInput(self.audio_input)
        self.capture_session.setRecorder(self.recorder)
        self.recorder.recorderStateChanged.connect(self._recorder_state_changed)
        self.recorder.errorOccurred.connect(self._recorder_error)
        self.record_timer = QTimer(self)
        self.record_timer.setInterval(100)
        self.record_timer.timeout.connect(self._check_record_boundary)

    def _build_ui(self) -> None:
        self.setWindowTitle("配音工作台")
        self.resize(1380, 880)
        self.setMinimumSize(980, 680)
        self.menuBar().hide()
        self._apply_theme()

        central = QWidget()
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(20, 14, 20, 18)
        main_layout.setSpacing(14)

        header = QFrame()
        header.setObjectName("topbar")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 10)
        header_layout.setSpacing(8)
        logo = QLabel("配")
        logo.setObjectName("logo")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header_layout.addWidget(logo)
        self.title_edit = QLineEdit()
        self.title_edit.setObjectName("projectTitle")
        self.title_edit.setMaximumWidth(360)
        self.title_edit.setMinimumWidth(210)
        self.title_edit.editingFinished.connect(self._title_changed)
        header_layout.addWidget(self.title_edit)
        self.video_name = QLabel("未载入视频")
        self.video_name.setObjectName("sourceTag")
        header_layout.addWidget(self.video_name)
        header_layout.addStretch(1)
        sample_button = QPushButton("载入示例台本")
        sample_button.clicked.connect(self._load_sample_script)
        header_layout.addWidget(sample_button)
        self.import_video_button = QPushButton("上传视频")
        self.import_video_button.setProperty("variant", "primary")
        self.import_video_button.clicked.connect(self._import_video)
        header_layout.addWidget(self.import_video_button)
        script_button = QPushButton("编辑台本")
        script_button.clicked.connect(self._edit_script)
        header_layout.addWidget(script_button)
        print_button = QPushButton("打印台本")
        print_button.clicked.connect(self._print_script)
        header_layout.addWidget(print_button)
        help_button = QPushButton("使用说明")
        help_button.clicked.connect(self._show_help)
        header_layout.addWidget(help_button)
        fullscreen_button = QPushButton("全屏")
        fullscreen_button.clicked.connect(
            lambda: self.showNormal() if self.isFullScreen() else self.showFullScreen()
        )
        header_layout.addWidget(fullscreen_button)
        main_layout.addWidget(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("mainSplitter")
        splitter.setChildrenCollapsible(False)
        main_layout.addWidget(splitter, 1)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 5, 0)
        left_layout.setSpacing(14)
        video_group, video_layout = self._make_card("① 视频画面")
        self.video_preview = VideoPreview(self.video_widget)
        self.video_preview.setMinimumHeight(280)
        video_layout.addWidget(self.video_preview, 1)
        controls = QHBoxLayout()
        self.play_button = QPushButton("播放")
        self.play_button.setProperty("variant", "primary")
        self.play_button.clicked.connect(self._toggle_playback)
        self.seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setRange(0, 0)
        self.seek_slider.sliderMoved.connect(self.player.setPosition)
        self.seek_slider.sliderPressed.connect(lambda: setattr(self, "_seeking", True))
        self.seek_slider.sliderReleased.connect(self._seek_released)
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setObjectName("timeLabel")
        controls.addWidget(self.play_button)
        controls.addWidget(self.seek_slider, 1)
        controls.addWidget(self.time_label)
        video_layout.addLayout(controls)
        settings = QHBoxLayout()
        self.version_combo = QComboBox()
        for key, name in VERSION_NAMES.items():
            self.version_combo.addItem(name, key)
        self.version_combo.currentIndexChanged.connect(self._version_changed)
        self.upload_version_button = QPushButton("上传此版本")
        self.upload_version_button.clicked.connect(self._import_video)
        self.remove_version_button = QPushButton("清除此版本")
        self.remove_version_button.clicked.connect(self._clear_version)
        self.speed_combo = QComboBox()
        for speed in ("0.5x", "0.75x", "1.0x", "1.25x", "1.5x"):
            self.speed_combo.addItem(speed, float(speed[:-1]))
        self.speed_combo.setCurrentIndex(2)
        self.speed_combo.currentIndexChanged.connect(
            lambda index: self.player.setPlaybackRate(self.speed_combo.itemData(index))
        )
        self.start_button = QPushButton("回到开头")
        self.start_button.clicked.connect(lambda: self.player.setPosition(0))
        settings.addWidget(self.version_combo)
        settings.addWidget(self.upload_version_button)
        settings.addWidget(self.remove_version_button)
        settings.addStretch(1)
        settings.addWidget(QLabel("速度"))
        settings.addWidget(self.speed_combo)
        settings.addWidget(self.start_button)
        video_layout.addLayout(settings)
        self.version_note = QLabel()
        self.version_note.setObjectName("versionNote")
        self.version_note.setWordWrap(True)
        video_layout.addWidget(self.version_note)
        left_layout.addWidget(video_group, 4)

        script_group, script_layout = self._make_card("英文台词")
        script_buttons = QHBoxLayout()
        for text, callback in (
            ("导入字幕", self._import_script),
            ("粘贴台词", self._paste_script),
            ("编辑台本", self._edit_script),
        ):
            button = QPushButton(text)
            button.clicked.connect(callback)
            script_buttons.addWidget(button)
        script_layout.addLayout(script_buttons)
        self.role_summary = QLabel("按角色归类显示，点击台词可跳转到对应时间")
        self.role_summary.setObjectName("roleSummary")
        script_layout.addWidget(self.role_summary)
        self.script_list = QListWidget()
        self.script_list.setObjectName("scriptList")
        self.script_list.setWordWrap(True)
        self.script_list.currentRowChanged.connect(self._select_script_line)
        script_layout.addWidget(self.script_list, 1)
        left_layout.addWidget(script_group, 2)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(5, 0, 0, 0)
        right_layout.setSpacing(14)
        group_box, group_contents = self._make_card("② 按组配音")
        group_layout = QGridLayout()
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.setHorizontalSpacing(8)
        group_layout.setVerticalSpacing(8)
        self.group_combo = QComboBox()
        self.group_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.group_combo.setMinimumContentsLength(8)
        self.group_combo.currentIndexChanged.connect(self._group_changed)
        self.add_group_button = QPushButton("添加组")
        self.add_group_button.clicked.connect(self._add_group)
        self.rename_group_button = QPushButton("重命名")
        self.rename_group_button.clicked.connect(self._rename_group)
        self.delete_group_button = QPushButton("删除组")
        self.delete_group_button.clicked.connect(self._delete_group)
        self.progress_label = QLabel("本组 0/0 句")
        self.add_group_button.setProperty("variant", "primary")
        group_layout.addWidget(self.group_combo, 0, 0, 1, 2)
        group_layout.addWidget(self.add_group_button, 0, 2)
        group_layout.addWidget(self.rename_group_button, 1, 0)
        group_layout.addWidget(self.delete_group_button, 1, 1)
        group_layout.addWidget(self.progress_label, 1, 2)
        group_contents.addLayout(group_layout)
        right_layout.addWidget(group_box)

        record_group, record_layout = self._make_card("录音与跟读")
        record_mode = QHBoxLayout()
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("逐句录", "line")
        self.mode_combo.addItem("整段录", "full")
        self.mode_combo.addItem("自由录音（无台本）", "free")
        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        self.line_label = QLabel("录制台词")
        self.line_combo = QComboBox()
        self.line_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.line_combo.setMinimumContentsLength(14)
        record_mode.addWidget(QLabel("模式"))
        record_mode.addWidget(self.mode_combo)
        record_mode.addWidget(self.line_label)
        record_mode.addWidget(self.line_combo, 1)
        record_layout.addLayout(record_mode)
        self.teleprompter = QListWidget()
        self.teleprompter.setObjectName("teleprompter")
        self.teleprompter.setWordWrap(True)
        self.teleprompter.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.teleprompter.setMinimumHeight(150)
        self.teleprompter.currentRowChanged.connect(self._select_teleprompter_line)
        record_layout.addWidget(self.teleprompter, 1)
        self.record_button = QPushButton("开始录音")
        self.record_button.setObjectName("recordButton")
        self.record_button.setProperty("variant", "record")
        self.record_button.setMinimumHeight(44)
        self.record_button.clicked.connect(self._toggle_recording)
        record_layout.addWidget(self.record_button)
        gain_row = QHBoxLayout()
        gain_row.addWidget(QLabel("配音增益"))
        self.gain_slider = QSlider(Qt.Orientation.Horizontal)
        self.gain_slider.setRange(10, 40)
        self.gain_slider.valueChanged.connect(self._gain_changed)
        self.gain_label = QLabel("2.2×")
        gain_row.addWidget(self.gain_slider, 1)
        gain_row.addWidget(self.gain_label)
        record_layout.addLayout(gain_row)
        self.gain_label.setObjectName("gainLabel")
        right_layout.addWidget(record_group, 2)

        takes_group, takes_layout = self._make_card("本组录音")
        self.take_list = QListWidget()
        self.take_list.setObjectName("takeList")
        self.take_list.setMinimumHeight(92)
        takes_layout.addWidget(self.take_list, 1)
        take_buttons = QHBoxLayout()
        self.play_take_button = QPushButton("试听选中")
        self.play_take_button.clicked.connect(self._play_selected_take)
        self.save_take_button = QPushButton("另存录音")
        self.save_take_button.clicked.connect(self._save_selected_take)
        self.delete_take_button = QPushButton("删除选中")
        self.delete_take_button.clicked.connect(self._delete_selected_take)
        self.clear_takes_button = QPushButton("清空本组")
        self.clear_takes_button.setProperty("variant", "quiet")
        self.clear_takes_button.clicked.connect(self._clear_group_takes)
        take_buttons.addWidget(self.play_take_button)
        take_buttons.addWidget(self.save_take_button)
        take_buttons.addWidget(self.delete_take_button)
        take_buttons.addWidget(self.clear_takes_button)
        takes_layout.addLayout(take_buttons)
        right_layout.addWidget(takes_group, 2)

        export_group_box, export_contents = self._make_card("导出")
        export_layout = QGridLayout()
        export_layout.setContentsMargins(0, 0, 0, 0)
        export_layout.setVerticalSpacing(8)
        self.quality_combo = QComboBox()
        self.quality_combo.addItem("高音质", "high")
        self.quality_combo.addItem("标准", "standard")
        self.quality_combo.addItem("省空间", "small")
        self.quality_combo.currentIndexChanged.connect(self._quality_changed)
        self.export_one_button = QPushButton("导出本组视频")
        self.export_one_button.setProperty("variant", "success")
        self.export_one_button.clicked.connect(lambda: self._begin_export(False))
        self.export_all_button = QPushButton("导出各组连续合辑")
        self.export_all_button.setProperty("variant", "primary")
        self.export_all_button.clicked.connect(lambda: self._begin_export(True))
        self.export_progress = QProgressBar()
        self.export_progress.setRange(0, 0)
        self.export_progress.hide()
        export_layout.addWidget(QLabel("配音音质"), 0, 0)
        export_layout.addWidget(self.quality_combo, 0, 1)
        export_layout.addWidget(self.export_one_button, 1, 0, 1, 2)
        export_layout.addWidget(self.export_all_button, 2, 0, 1, 2)
        export_layout.addWidget(self.export_progress, 3, 0, 1, 2)
        export_contents.addLayout(export_layout)
        right_layout.addWidget(export_group_box)

        left_scroll = QScrollArea()
        left_scroll.setObjectName("leftScroll")
        left_scroll.setWidgetResizable(True)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left.setMinimumWidth(0)
        left_scroll.setWidget(left)
        splitter.addWidget(left_scroll)
        right_scroll = QScrollArea()
        right_scroll.setObjectName("rightScroll")
        right_scroll.setWidgetResizable(True)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right_scroll.setFrameShape(QFrame.Shape.NoFrame)
        right.setMinimumWidth(0)
        right_scroll.setWidget(right)
        splitter.addWidget(right_scroll)
        splitter.setSizes([900, 480])
        splitter.setStretchFactor(0, 7)
        splitter.setStretchFactor(1, 4)
        self.setCentralWidget(central)
        self.statusBar().showMessage("录音和项目设置保存在本机；媒体不会上传。")
        self._seeking = False

    @staticmethod
    def _make_card(title: str) -> tuple[QFrame, QVBoxLayout]:
        frame = QFrame()
        frame.setObjectName("card")
        frame.setFrameShape(QFrame.Shape.StyledPanel)
        shadow = QGraphicsDropShadowEffect(frame)
        shadow.setBlurRadius(22)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(16, 24, 40, 16))
        frame.setGraphicsEffect(shadow)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(15, 13, 15, 14)
        layout.setSpacing(10)
        heading = QLabel(title)
        heading.setObjectName("cardTitle")
        layout.addWidget(heading)
        content = QVBoxLayout()
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(9)
        layout.addLayout(content, 1)
        return frame, content

    def _apply_theme(self) -> None:
        font = QFont("Microsoft YaHei UI" if sys.platform == "win32" else "Sans Serif", 10)
        font.setStyleHint(QFont.StyleHint.SansSerif)
        self.setFont(font)
        self.setStyleSheet(
            """
            QMainWindow, QWidget#centralwidget { background: #f5f6f8; color: #1f2328; }
            QFrame#topbar { background: transparent; border: 0; }
            QLabel#logo {
                background: #2563eb; color: white; border-radius: 10px;
                font-size: 17px; font-weight: 700; min-width: 36px; max-width: 36px;
                min-height: 36px; max-height: 36px;
            }
            QLineEdit#projectTitle {
                border: 1px solid transparent; background: transparent; padding: 5px 8px;
                font-size: 14px; font-weight: 600;
            }
            QLineEdit#projectTitle:hover, QLineEdit#projectTitle:focus {
                border-color: #e5e7eb; background: white;
            }
            QLabel#sourceTag {
                color: #4338ca; background: #eef2ff; border-radius: 10px;
                padding: 4px 10px; font-size: 9pt;
            }
            QFrame#card {
                background: #ffffff; border: 1px solid #e5e7eb; border-radius: 14px;
            }
            QLabel#cardTitle { color: #1f2328; font-size: 11pt; font-weight: 600; }
            QLabel#roleSummary, QLabel#versionNote { color: #6b7280; font-size: 9pt; }
            QLabel#timeLabel, QLabel#gainLabel { color: #6b7280; font-size: 9pt; }
            QFrame#videoPlaceholder { background: #0f172a; border: 0; border-radius: 10px; }
            QLabel#videoPlaceholderIcon { color: #60a5fa; font-size: 28pt; }
            QLabel#videoPlaceholderTitle { color: #f8fafc; font-size: 13pt; font-weight: 600; }
            QLabel#videoPlaceholderHint { color: #94a3b8; font-size: 9pt; }
            QVideoWidget { background: #0b1220; border-radius: 10px; }
            QPushButton {
                color: #1f2328; background: white; border: 1px solid #e5e7eb;
                border-radius: 9px; padding: 7px 12px; min-height: 20px;
            }
            QPushButton:hover { background: #fafafa; border-color: #c7cbd1; }
            QPushButton:pressed { background: #f1f5f9; }
            QPushButton:disabled { color: #9ca3af; background: #f3f4f6; }
            QPushButton[variant="primary"] {
                color: white; background: #2563eb; border-color: #2563eb; font-weight: 600;
            }
            QPushButton[variant="primary"]:hover { background: #1d4ed8; }
            QPushButton[variant="success"] {
                color: white; background: #059669; border-color: #059669; font-weight: 600;
            }
            QPushButton[variant="success"]:hover { background: #047857; }
            QPushButton[variant="quiet"] { color: #6b7280; }
            QPushButton[variant="record"] {
                color: white; background: #dc2626; border: 0; border-radius: 12px;
                font-size: 11pt; font-weight: 600; min-height: 30px;
            }
            QPushButton[variant="record"]:hover { background: #b91c1c; }
            QPushButton[variant="recording"] {
                color: white; background: #111827; border: 0; border-radius: 12px;
                font-size: 11pt; font-weight: 600; min-height: 30px;
            }
            QLineEdit, QComboBox, QPlainTextEdit, QTableWidget {
                color: #1f2328; background: white; border: 1px solid #e5e7eb;
                border-radius: 8px; padding: 6px 9px; selection-background-color: #2563eb;
            }
            QComboBox { min-height: 20px; }
            QComboBox::drop-down { border: 0; width: 24px; }
            QListWidget {
                color: #1f2328; background: white; border: 1px solid #e5e7eb;
                border-radius: 10px; padding: 5px; outline: 0;
            }
            QListWidget::item { border-radius: 7px; padding: 7px 8px; }
            QListWidget::item:hover { background: #f8fafc; }
            QListWidget::item:selected { color: #1e3a8a; background: #eff6ff; }
            QListWidget#teleprompter { font-size: 11pt; }
            QListWidget#scriptList { font-size: 9.5pt; }
            QSlider::groove:horizontal { height: 6px; background: #e8eaee; border-radius: 3px; }
            QSlider::sub-page:horizontal { background: #2563eb; border-radius: 3px; }
            QSlider::handle:horizontal {
                width: 14px; margin: -5px 0; border-radius: 7px;
                background: white; border: 2px solid #2563eb;
            }
            QProgressBar {
                background: #eef0f3; border: 0; border-radius: 5px;
                text-align: center; min-height: 10px;
            }
            QProgressBar::chunk { background: #22c55e; border-radius: 5px; }
            QStatusBar { color: #6b7280; background: transparent; }
            QSplitter::handle { background: transparent; width: 10px; }
            QScrollArea { background: transparent; }
            QScrollBar:vertical { width: 8px; background: transparent; margin: 2px; }
            QScrollBar::handle:vertical { background: #cbd5e1; border-radius: 4px; min-height: 26px; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            """
        )

    def _restore_controls(self) -> None:
        self.title_edit.setText(self.state.title)
        if not self.state.lines:
            self.state.mode = "free"
        self._fill_groups()
        self._select_combo_data(self.mode_combo, self.state.mode)
        self._select_combo_data(self.version_combo, self.state.version)
        self._select_combo_data(self.quality_combo, self.state.quality)
        self.speed_combo.setCurrentIndex(2)
        self.gain_slider.setValue(round(self.state.gain * 10))
        if self.state.lines:
            self._fill_line_combos()
        self._update_record_mode()
        self._load_active_video()

    @staticmethod
    def _select_combo_data(combo: QComboBox, value: str) -> None:
        index = combo.findData(value)
        if index >= 0:
            blocker = QSignalBlocker(combo)
            combo.setCurrentIndex(index)
            del blocker

    def _save(self) -> None:
        try:
            self.store.save(self.state)
        except OSError as error:
            LOGGER.exception("Failed to save project")
            self.statusBar().showMessage(f"无法保存项目设置：{error}", 10000)

    def _title_changed(self) -> None:
        self.state.title = self.title_edit.text().strip() or "配音工作台"
        self._save()

    def _fill_groups(self) -> None:
        blocker = QSignalBlocker(self.group_combo)
        self.group_combo.clear()
        for group in self.state.groups:
            self.group_combo.addItem(group.name, group.id)
        index = self.group_combo.findData(self.state.current_group)
        self.group_combo.setCurrentIndex(max(index, 0))
        del blocker

    def _fill_line_combos(self) -> None:
        selected = self.line_combo.currentData()
        blocker = QSignalBlocker(self.line_combo)
        self.line_combo.clear()
        for line in ordered_lines(self.state.lines):
            label = f"{format_time(line.start)} · {line.speaker or '未标注'} · {line.text}"
            self.line_combo.addItem(label, line.id)
        index = self.line_combo.findData(selected)
        self.line_combo.setCurrentIndex(max(0, index))
        del blocker
        blocker = QSignalBlocker(self.teleprompter)
        self.teleprompter.clear()
        self._line_rows: list[Line] = ordered_lines(self.state.lines)
        if not self._line_rows:
            item = QListWidgetItem("导入台本为可选项。切换“自由录音”即可直接开始录音。")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.teleprompter.addItem(item)
        for line in self._line_rows:
            text = f"{line.speaker + ': ' if line.speaker else ''}{line.text}"
            self.teleprompter.addItem(QListWidgetItem(text))
        del blocker

    def _render_lines(self) -> None:
        selected = self.script_list.currentItem()
        selected_id = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        blocker = QSignalBlocker(self.script_list)
        self.script_list.clear()
        self._script_rows = ordered_lines(self.state.lines)
        previous_speaker = None
        for line in self._script_rows:
            speaker = line.speaker or "未标注"
            if speaker != previous_speaker:
                header = QListWidgetItem(f"▶ {speaker}")
                header.setFlags(Qt.ItemFlag.NoItemFlags)
                header.setBackground(QColor("#eff6ff"))
                header.setForeground(QColor("#2563eb"))
                header.setFont(QFont(self.font().family(), 10, QFont.Weight.DemiBold))
                self.script_list.addItem(header)
                previous_speaker = speaker
            item = QListWidgetItem(
                f"{format_time(line.start)}   {line.speaker or '未标注'}  ·  {line.text}"
            )
            item.setData(Qt.ItemDataRole.UserRole, line.id)
            self.script_list.addItem(item)
            if line.id == selected_id:
                self.script_list.setCurrentItem(item)
        del blocker
        speakers = {line.speaker or "未标注" for line in self.state.lines}
        self.role_summary.setText(
            (
                f"{len(speakers)} 个角色 · {len(self.state.lines)} 句台词"
                "　点击台词可跳转视频，逐句录音按角色归类"
                if self.state.lines
                else "台本是可选项 · 可导入字幕分句，也可直接自由录音"
            )
        )
        self._fill_line_combos()
        self._update_record_mode()
        self._render_takes()

    def _render_takes(self) -> None:
        self.take_list.clear()
        group = self.state.current_group
        labels = {line.id: line for line in self.state.lines}
        keys = [key for key in self.state.takes if key.startswith(f"{group}::")]
        keys.sort(key=lambda key: self._take_sort_key(key, labels))
        for key in keys:
            path = Path(self.state.takes[key])
            if not path.is_file():
                continue
            _, _, item_id = key.partition("::")
            line = labels.get(item_id)
            label = (
                f"{line.speaker or '未标注'} · {format_time(line.start)} · {line.text}"
                if line
                else ("自由录音" if not self.state.lines else "整段录音")
            )
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.take_list.addItem(item)
        self._update_group_progress()

    @staticmethod
    def _take_sort_key(key: str, labels: dict[str, Line]) -> tuple[float, str]:
        line_id = key.partition("::")[2]
        line = labels.get(line_id)
        return (line.start if line else float("inf"), key)

    def _update_group_progress(self) -> None:
        if not self.state.lines:
            self.progress_label.setText("自由录音")
            return
        saved = sum(
            1
            for line in self.state.lines
            if Path(self.state.takes.get(take_key(self.state.current_group, line.id), "")).is_file()
        )
        self.progress_label.setText(f"本组 {saved}/{len(self.state.lines)} 句")

    def _load_active_video(self) -> None:
        path = self.state.videos.get(self.state.version)
        if not path or not Path(path).is_file():
            path = next((candidate for candidate in self.state.videos.values() if Path(candidate).is_file()), "")
        if path:
            self._active_video_path = str(Path(path).resolve())
            self.player.setSource(QUrl.fromLocalFile(str(Path(path).resolve())))
            self.video_name.setText(Path(path).name)
            self.video_preview.set_video_loaded(True)
        else:
            self._active_video_path = None
            self.player.setSource(QUrl())
            self.video_name.setText("未载入视频")
            self.video_preview.set_video_loaded(False)
        self._update_version_note()

    def _update_version_note(self) -> None:
        path = self.state.videos.get(self.state.version)
        note = f"当前：{VERSION_NAMES[self.state.version]}"
        if self.state.version == "partial" and not path:
            note += "。上传留音效版本后，导出时会保留视频原声。"
        elif self.state.version == "original":
            note += "。导出会把视频原声与配音混合。"
        elif self.state.version == "full":
            note += "。适合使用已消音的视频。"
        self.version_note.setText(note)

    def _duration_changed(self, duration: int) -> None:
        self.seek_slider.setRange(0, max(0, duration))
        self._update_progress(self.player.position())

    def _update_progress(self, position: int) -> None:
        duration = self.player.duration()
        if not getattr(self, "_seeking", False):
            blocker = QSignalBlocker(self.seek_slider)
            self.seek_slider.setValue(position)
            del blocker
        self.time_label.setText(f"{format_time(position / 1000)} / {format_time(duration / 1000)}")
        current = next(
            (
                line.id
                for line in self.state.lines
                if line.start <= position / 1000 < line.end
            ),
            None,
        )
        for row, line in enumerate(getattr(self, "_line_rows", [])):
            item = self.teleprompter.item(row)
            if item:
                item.setBackground(
                    QColor("#dbeafe") if line.id == current else QColor("#ffffff")
                )

    def _seek_released(self) -> None:
        self._seeking = False
        self.player.setPosition(self.seek_slider.value())

    def _playback_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        self.play_button.setText(
            "暂停" if state == QMediaPlayer.PlaybackState.PlayingState else "播放"
        )

    def _media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if (
            status == QMediaPlayer.MediaStatus.EndOfMedia
            and self._recording
            and self.state.mode != "free"
        ):
            self._stop_recording()

    def _toggle_playback(self) -> None:
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            return
        if self.player.duration() and self.player.position() >= self.player.duration():
            self.player.setPosition(0)
        self.player.play()

    def _version_changed(self, index: int) -> None:
        if index < 0:
            return
        self.state.version = str(self.version_combo.itemData(index))
        self._save()
        self._load_active_video()

    def _import_video(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择视频",
            "",
            "视频文件 (*.mp4 *.mov *.mkv *.avi *.webm);;所有文件 (*)",
        )
        if not path:
            return
        self.state.videos[self.state.version] = path
        self._save()
        self._load_active_video()
        self.statusBar().showMessage(f"已载入「{Path(path).name}」到{VERSION_NAMES[self.state.version]}", 5000)

    def _clear_version(self) -> None:
        path = self.state.videos.pop(self.state.version, None)
        if path:
            self._save()
            self._load_active_video()

    def _group_changed(self, index: int) -> None:
        if index < 0:
            return
        self.state.current_group = str(self.group_combo.itemData(index))
        self._save()
        self._render_takes()

    def _add_group(self) -> None:
        name, accepted = QInputDialog.getText(self, "添加组", "组名")
        if not accepted:
            return
        name = name.strip()
        if not name:
            QMessageBox.warning(self, "组名无效", "组名不能为空。")
            return
        group = Group.create(name)
        self.state.groups.append(group)
        self.state.current_group = group.id
        self._fill_groups()
        self._save()
        self._render_takes()

    def _rename_group(self) -> None:
        group = next((item for item in self.state.groups if item.id == self.state.current_group), None)
        if group is None:
            return
        name, accepted = QInputDialog.getText(self, "重命名组", "组名", text=group.name)
        if accepted and name.strip():
            group.name = name.strip()
            self._fill_groups()
            self._save()

    def _delete_group(self) -> None:
        if len(self.state.groups) <= 1:
            QMessageBox.information(self, "无法删除", "至少保留一个组。")
            return
        group_id = self.state.current_group
        answer = QMessageBox.question(self, "删除组", "删除此组及其所有录音？")
        if answer != QMessageBox.StandardButton.Yes:
            return
        for key in [key for key in self.state.takes if key.startswith(f"{group_id}::")]:
            self.store.remove_recording(self.state.takes.pop(key))
        self.state.groups = [group for group in self.state.groups if group.id != group_id]
        self.state.current_group = self.state.groups[0].id
        self._fill_groups()
        self._save()
        self._render_takes()

    def _mode_changed(self, index: int) -> None:
        if index >= 0:
            self.state.mode = str(self.mode_combo.itemData(index))
            self._update_record_mode()
            self._save()

    def _update_record_mode(self) -> None:
        is_line_mode = self.state.mode == "line" and bool(self.state.lines)
        self.line_label.setVisible(is_line_mode)
        self.line_combo.setEnabled(is_line_mode)
        self.line_combo.setVisible(is_line_mode)
        if self.state.lines:
            self.teleprompter.setToolTip(
                "逐句录音时按所选台词的时间自动停止；整段或自由录音需要手动停止。"
            )

    def _select_script_line(self, row: int) -> None:
        item = self.script_list.item(row) if row >= 0 else None
        line_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        line = next((value for value in self.state.lines if value.id == line_id), None)
        if line:
            self.player.setPosition(round(line.start * 1000))
            index = self.teleprompter_row(line.id)
            if index >= 0:
                blocker = QSignalBlocker(self.teleprompter)
                self.teleprompter.setCurrentRow(index)
                del blocker

    def teleprompter_row(self, line_id: str) -> int:
        return next((row for row, line in enumerate(self._line_rows) if line.id == line_id), -1)

    def _select_teleprompter_line(self, row: int) -> None:
        if 0 <= row < len(getattr(self, "_line_rows", [])):
            self.player.setPosition(round(self._line_rows[row].start * 1000))

    def _toggle_recording(self) -> None:
        if self._recording:
            self._stop_recording()
            return
        if QMediaDevices.defaultAudioInput().isNull():
            QMessageBox.warning(self, "找不到麦克风", "请连接或启用麦克风后重试。")
            return
        line = None
        if self.state.mode == "line" and self.state.lines:
            line_id = self.line_combo.currentData()
            line = next((item for item in self.state.lines if item.id == line_id), None)
            if line is None:
                QMessageBox.warning(self, "没有可录台词", "请先选择一句台词。")
                return
        self._record_key = take_key(self.state.current_group, line.id if line else None)
        output = self.store.recording_path(self._record_key)
        output.unlink(missing_ok=True)
        if line:
            self.player.setPosition(round(line.start * 1000))
        else:
            self.player.setPosition(0)
        media_format = QMediaFormat()
        media_format.setFileFormat(QMediaFormat.FileFormat.Wave)
        media_format.setAudioCodec(QMediaFormat.AudioCodec.Wave)
        self.recorder.setMediaFormat(media_format)
        self.recorder.setAudioSampleRate(44100)
        self.recorder.setAudioChannelCount(1)
        self.recorder.setOutputLocation(QUrl.fromLocalFile(str(output)))
        self._recording = True
        self.record_button.setText("停止录音")
        self.record_button.setProperty("variant", "recording")
        self.record_button.style().unpolish(self.record_button)
        self.record_button.style().polish(self.record_button)
        self.record_timer.start()
        self.recorder.record()
        if self._active_video_path:
            self.player.play()

    def _check_record_boundary(self) -> None:
        if not self._recording:
            return
        if self.state.mode == "line" and self.state.lines:
            line = next((item for item in self.state.lines if take_key(self.state.current_group, item.id) == self._record_key), None)
            if line and self.player.position() >= round(line.end * 1000):
                self._stop_recording()
        elif (
            self.state.mode == "full"
            and self._active_video_path
            and self.player.duration()
            and self.player.position() >= self.player.duration()
        ):
            self._stop_recording()

    def _stop_recording(self) -> None:
        if not self._recording:
            return
        self.record_timer.stop()
        self.player.pause()
        self.record_button.setText("开始录音")
        self.record_button.setProperty("variant", "record")
        self.record_button.style().unpolish(self.record_button)
        self.record_button.style().polish(self.record_button)
        self.recorder.stop()

    def _recorder_state_changed(self, state: QMediaRecorder.RecorderState) -> None:
        if state != QMediaRecorder.RecorderState.StoppedState or not self._recording:
            return
        self._recording = False
        self.record_timer.stop()
        self.record_button.setText("开始录音")
        self.record_button.setProperty("variant", "record")
        self.record_button.style().unpolish(self.record_button)
        self.record_button.style().polish(self.record_button)
        output = self.store.recording_path(self._record_key or "")
        if not output.is_file() or output.stat().st_size < 44:
            self.statusBar().showMessage("录音文件没有生成；请检查麦克风和 Qt 多媒体录制支持。", 10000)
            self._record_key = None
            self._finish_pending_close()
            return
        self.state.takes[self._record_key or ""] = str(output)
        self._save()
        self._render_lines()
        self.statusBar().showMessage("录音已保存到本机。", 5000)
        self._record_key = None
        self._finish_pending_close()

    def _finish_pending_close(self) -> None:
        if self._closing_after_recording:
            self._closing_after_recording = False
            QTimer.singleShot(0, self.close)

    def _recorder_error(self, _error: QMediaRecorder.Error, message: str) -> None:
        if message:
            self.statusBar().showMessage(f"录音失败：{message}", 10000)
        if self._recording:
            self._stop_recording()

    def _gain_changed(self, value: int) -> None:
        self.state.gain = value / 10
        self.gain_label.setText(f"{self.state.gain:.1f}×")
        self._save()

    def _quality_changed(self, index: int) -> None:
        if index >= 0:
            self.state.quality = str(self.quality_combo.itemData(index))
            self._save()

    def _play_selected_take(self) -> None:
        item = self.take_list.currentItem()
        if not item:
            return
        path = self.state.takes.get(item.data(Qt.ItemDataRole.UserRole))
        if path and Path(path).is_file():
            self.take_player.setSource(QUrl.fromLocalFile(str(Path(path).resolve())))
            self.take_player.play()
        else:
            QMessageBox.warning(self, "录音不存在", "所选录音文件已不存在。")

    def _delete_selected_take(self) -> None:
        item = self.take_list.currentItem()
        if not item:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        path = self.state.takes.pop(key, None)
        if path:
            self.store.remove_recording(path)
            self._save()
            self._render_takes()

    def _save_selected_take(self) -> None:
        item = self.take_list.currentItem()
        if not item:
            QMessageBox.information(self, "未选择录音", "请先选择要另存的录音。")
            return
        path = self.state.takes.get(item.data(Qt.ItemDataRole.UserRole))
        if not path or not Path(path).is_file():
            QMessageBox.warning(self, "录音不存在", "所选录音文件已不存在。")
            return
        output, _ = QFileDialog.getSaveFileName(
            self,
            "另存录音",
            f"{self.state.title}_配音.wav",
            "WAV 音频 (*.wav)",
        )
        if not output:
            return
        if Path(output).suffix.lower() != ".wav":
            output += ".wav"
        try:
            shutil.copy2(path, output)
        except OSError as error:
            QMessageBox.critical(self, "保存录音失败", str(error))
            return
        self.statusBar().showMessage(f"录音已另存到：{output}", 8000)

    def _clear_group_takes(self) -> None:
        prefix = f"{self.state.current_group}::"
        keys = [key for key in self.state.takes if key.startswith(prefix)]
        if not keys:
            return
        if QMessageBox.question(self, "清空录音", "删除本组的全部录音？") != QMessageBox.StandardButton.Yes:
            return
        for key in keys:
            self.store.remove_recording(self.state.takes.pop(key))
        self._save()
        self._render_takes()

    def _import_script(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "导入字幕", "", "字幕文件 (*.srt *.vtt *.txt);;所有文件 (*)"
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
            lines = parse_srt(text)
        except (OSError, UnicodeError, ValueError) as error:
            QMessageBox.warning(self, "字幕导入失败", str(error))
            return
        self._set_lines(lines)
        self.statusBar().showMessage(f"已导入 {len(lines)} 句字幕：{Path(path).name}", 5000)

    def _paste_script(self) -> None:
        dialog = ScriptPasteDialog(self.player.duration() / 1000 or 20, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self._set_lines(dialog.parsed_lines())
        except ValueError as error:
            QMessageBox.warning(self, "台本格式错误", str(error))

    def _load_sample_script(self) -> None:
        self._set_lines(
            [
                Line.create(0, 4, "Mia", "Welcome to the studio."),
                Line.create(4, 8, "Leo", "I am ready to record."),
                Line.create(8, 12, "Mia", "Let us begin with the first line."),
            ]
        )

    def _edit_script(self) -> None:
        dialog = ScriptEditDialog(self.state.lines, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self._set_lines(dialog.parsed_lines())
        except ValueError as error:
            QMessageBox.warning(self, "台本内容错误", str(error))

    def _set_lines(self, lines: list[Line]) -> None:
        self.state.lines = lines
        self._save()
        self._render_lines()
        self._update_progress(self.player.position())

    def _print_script(self) -> None:
        if not self.state.lines:
            QMessageBox.information(self, "没有台本", "请先导入台本。")
            return
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        dialog = QPrintDialog(printer, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        rows = "".join(
            "<tr><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                format_time(line.start),
                html.escape(line.speaker),
                html.escape(line.text),
            )
            for line in ordered_lines(self.state.lines)
        )
        document = QTextDocument()
        document.setHtml(
            f"<h1>{html.escape(self.state.title)} · 英文台词本</h1>"
            "<p>组别：____________　姓名：____________</p>"
            "<table border='1' cellspacing='0' cellpadding='6' width='100%'>"
            "<tr><th>时间</th><th>角色</th><th>英文台词</th></tr>"
            f"{rows}</table>"
        )
        document.print(printer)

    def _begin_export(self, all_groups: bool) -> None:
        if self._export_worker and self._export_worker.isRunning():
            return
        video = self.state.videos.get(self.state.version)
        if not video or not Path(video).is_file():
            video = next((path for path in self.state.videos.values() if Path(path).is_file()), None)
        if not video:
            QMessageBox.warning(self, "未载入视频", "请先上传一个视频文件。")
            return
        if not self._ffmpeg:
            self._configure_ffmpeg()
        if not self._ffmpeg:
            return

        groups = self.state.groups if all_groups else [
            group for group in self.state.groups if group.id == self.state.current_group
        ]
        export_data = []
        for group in groups:
            takes = []
            for line in self.state.lines:
                path = self.state.takes.get(take_key(group.id, line.id))
                if path and Path(path).is_file():
                    takes.append((path, line.start))
            full = self.state.takes.get(take_key(group.id, None))
            if full and Path(full).is_file():
                takes.append((full, 0.0))
            if takes:
                export_data.append((group.name, takes))
        if not export_data:
            QMessageBox.information(
                self, "没有录音", "选中的组还没有可用录音。录音无需先导入台本或生成成品。"
            )
            return
        suggested = f"{self.state.title}_{'各组合辑' if all_groups else groups[0].name}.mp4"
        suggested = "".join(
            "_" if character in '<>:"/\\|?*' or ord(character) < 32 else character
            for character in suggested
        ).rstrip(" .")
        output, _ = QFileDialog.getSaveFileName(
            self, "导出视频", suggested, "MP4 视频 (*.mp4)"
        )
        if not output:
            return
        if Path(output).suffix.lower() != ".mp4":
            output += ".mp4"
        if Path(output).resolve() == Path(video).resolve():
            QMessageBox.warning(self, "导出路径无效", "导出文件不能覆盖当前视频源。")
            return
        self._export_worker = ExportWorker(
            self._ffmpeg,
            video,
            export_data,
            output,
            QUALITY_BITRATES[self.state.quality],
            self.state.gain,
        )
        self._export_worker.succeeded.connect(self._export_succeeded)
        self._export_worker.failed.connect(self._export_failed)
        self._set_exporting(True)
        self._export_worker.start()

    def _configure_ffmpeg(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择 FFmpeg 可执行文件")
        if not path:
            return
        if Path(path).name.lower() not in {"ffmpeg", "ffmpeg.exe"}:
            QMessageBox.warning(self, "文件无效", "请选择 ffmpeg 或 ffmpeg.exe。")
            return
        self._ffmpeg = path

    def _set_exporting(self, exporting: bool) -> None:
        self.export_one_button.setEnabled(not exporting)
        self.export_all_button.setEnabled(not exporting)
        self.export_progress.setVisible(exporting)
        if exporting:
            self.statusBar().showMessage("正在合成视频，请稍候……")

    def _export_succeeded(self, output: str) -> None:
        self._set_exporting(False)
        self.statusBar().showMessage(f"导出完成：{output}", 10000)
        QMessageBox.information(self, "导出完成", f"视频已保存：\n{output}")

    def _export_failed(self, error: str) -> None:
        self._set_exporting(False)
        QMessageBox.critical(self, "导出失败", error)

    def _show_help(self) -> None:
        QMessageBox.information(
            self,
            "使用说明",
            "1. 上传视频，并按需分别载入完全消音、留音效或原声版本。\n"
            "2. 导入 SRT/VTT 台本是可选的；没有台本时可选择“自由录音”。\n"
            "3. 录音独立保存，不需要先合成成品；录音列表可试听或另存 WAV。\n"
            "4. 有台本时可选择逐句或整段录音；逐句录制会按台词时间自动停止。\n"
            "5. 项目设置和录音存储在本机应用数据目录；导出 MP4 需 FFmpeg。\n"
            "6. 录音时使用耳机可避免视频声音串入麦克风。",
        )

    def closeEvent(self, event) -> None:
        if self._recording:
            self._closing_after_recording = True
            self._stop_recording()
            event.ignore()
            return
        self.player.stop()
        self.take_player.stop()
        self._save()
        if self._export_worker and self._export_worker.isRunning():
            QMessageBox.information(self, "正在导出", "请等待视频导出完成后再关闭工作台。")
            event.ignore()
            return
        super().closeEvent(event)
