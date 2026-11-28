import QtQuick
import QtQuick.Layouts
import QtQuick.Shapes
import QtQuick.Window

Window {
    id: window
    width: 1080
    height: 700
    minimumWidth: 980
    minimumHeight: 660
    visible: false
    color: bg
    title: "DP-HS-1015 Monitor"
    flags: Qt.Window | Qt.FramelessWindowHint
    onClosing: function(close) { close.accepted = false; backend.hideWindow() }

    // Everything the window shows comes from one snapshot built in Python.
    property var v: backend.view

    readonly property color bg: "#08121d"
    readonly property color panel: "#0c1926"
    readonly property color card: "#101f2d"
    readonly property color line: "#1e3447"
    readonly property color primary: "#f2f7fd"
    readonly property color secondary: "#8ea7be"
    readonly property color faint: "#5b7690"
    readonly property color blue: "#2f95ff"
    readonly property color cyan: "#22b8ff"
    readonly property color green: "#42e07f"
    readonly property color amber: "#ffb648"
    readonly property color red: "#ff5364"

    function levelColor(level) {
        if (level < 0) return faint
        if (level <= 10) return red
        if (level <= 25) return amber
        return green
    }
    function statusColor(kind) {
        if (kind === "offline") return faint
        if (kind === "charging") return cyan
        return green
    }

    // Icon outlines on a 24 px grid.
    readonly property var icons: ({
        link: "M12 20v-8 M8.5 15.5a5 5 0 0 1 0-7 M15.5 8.5a5 5 0 0 1 0 7 M5.6 18.4a9 9 0 0 1 0-12.8 M18.4 5.6a9 9 0 0 1 0 12.8",
        clock: "M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18z M12 7.5V12l3 2",
        trend: "M3 7l6 6l4-4l8 8 M21 12v5h-5",
        hourglass: "M7 3h10 M7 21h10 M8 3v3.5a4 4 0 0 0 1.2 2.8L12 12l2.8-2.7A4 4 0 0 0 16 6.5V3 M8 21v-3.5a4 4 0 0 1 1.2-2.8L12 12l2.8 2.7a4 4 0 0 1 1.2 2.8V21",
        dongle: "M9 2.5h6V8H9z M7 8h10v8a5 5 0 0 1-5 5a5 5 0 0 1-5-5z",
        bluetooth: "M7 7l10 10l-5 4V3l5 4L7 17",
        bolt: "M13 2.5L4.5 13.5H11l-1 8L18.5 10.5H12z",
        doc: "M6.5 3h8L19 7.5V21H6.5z M14 3v5h5 M9.5 13h6 M9.5 17h6",
        chart: "M4 19V5 M4 19h16 M7.5 15l3.5-4l3 2.5L19 8",
        headset: "M4 15v-3a8 8 0 0 1 16 0v3 M4 14h2.5a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1z M20 14h-2.5a1 1 0 0 0-1 1v4a1 1 0 0 0 1 1H19a1 1 0 0 0 1-1z",
        minimize: "M6 12h12",
        maximize: "M7 7h10v10H7z",
        close: "M7 7l10 10 M17 7L7 17"
    })

    component AppText: Text {
        color: window.primary
        font.family: "Segoe UI"
        renderType: Text.NativeRendering
    }

    component Icon: Shape {
        id: glyph
        property string name: ""
        property color tint: window.secondary
        property real size: 20
        property real weight: 1.7
        width: size; height: size
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: glyph.tint; strokeWidth: glyph.weight; fillColor: "transparent"
            capStyle: ShapePath.RoundCap; joinStyle: ShapePath.RoundJoin
            scale: Qt.size(glyph.size / 24, glyph.size / 24)
            PathSvg { path: window.icons[glyph.name] || "" }
        }
    }

    component Panel: Rectangle {
        radius: 16
        color: window.panel
        border.color: window.line
        border.width: 1
    }

    component InfoCard: Rectangle {
        id: info
        property string icon: ""
        property string caption: ""
        property string value: ""
        property string detail: ""
        property color accent: window.secondary
        property bool dim: false
        Layout.fillWidth: true
        Layout.preferredHeight: 94
        radius: 12
        color: window.card
        border.color: "#182c3d"
        border.width: 1
        Row {
            x: 14; y: 12; spacing: 8
            Icon { name: info.icon; size: 16; tint: info.accent; anchors.verticalCenter: parent.verticalCenter }
            AppText { text: info.caption; color: window.secondary; font.pixelSize: 13 }
        }
        AppText {
            x: 14; y: 34; width: parent.width - 28
            text: info.value; elide: Text.ElideRight
            color: info.dim ? window.secondary : window.primary
            font.pixelSize: 20; font.weight: Font.DemiBold
        }
        AppText {
            x: 14; y: 63; width: parent.width - 28
            text: info.detail; elide: Text.ElideRight
            color: window.faint; font.pixelSize: 12
        }
    }

    component ActionButton: Rectangle {
        id: action
        property string text: ""
        property string icon: ""
        property bool primaryAction: false
        signal clicked()
        Layout.preferredHeight: 44
        radius: 11
        activeFocusOnTab: true
        color: primaryAction ? (press.pressed ? "#1873d6" : (press.containsMouse ? "#3b9dff" : window.blue))
                             : (press.pressed ? "#132434" : (press.containsMouse ? "#1a3044" : "#142636"))
        border.width: activeFocus ? 2 : 1
        border.color: activeFocus ? "#9fd0ff" : (primaryAction ? "#5aaeff" : "#274056")
        Keys.onReturnPressed: clicked()
        Keys.onSpacePressed: clicked()
        Row {
            anchors.centerIn: parent; spacing: 9
            Icon { name: action.icon; size: 17; weight: 1.9; tint: action.primaryAction ? "#ffffff" : window.secondary; anchors.verticalCenter: parent.verticalCenter }
            AppText { text: action.text; font.pixelSize: 14; font.weight: Font.DemiBold; color: action.primaryAction ? "#ffffff" : window.primary }
        }
        MouseArea { id: press; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: action.clicked() }
    }

    component RangeButton: Rectangle {
        id: range
        property string text: ""
        property int hours: 1
        readonly property bool selected: backend.historyRangeHours === hours
        width: label.implicitWidth + 22; height: 28; radius: 8
        color: selected ? "#16406b" : (rangeMouse.containsMouse ? "#162b3d" : "transparent")
        border.width: 1
        border.color: selected ? "#2f7fd0" : "#22394d"
        AppText { id: label; anchors.centerIn: parent; text: range.text; font.pixelSize: 12; font.weight: Font.DemiBold; color: range.selected ? "#ffffff" : window.secondary }
        MouseArea { id: rangeMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: backend.setHistoryHours(range.hours) }
    }

    Rectangle {
        anchors.fill: parent
        color: window.bg
        border.color: "#25405a"
        border.width: 1

        // ------------------------------------------------------------ title bar
        Item {
            id: titleBar
            height: 46; anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            DragHandler { target: null; onActiveChanged: if (active) window.startSystemMove() }
            TapHandler { onDoubleTapped: window.visibility === Window.Maximized ? window.showNormal() : window.showMaximized() }
            Image {
                id: titleIcon
                x: 16; width: 20; height: 20; anchors.verticalCenter: parent.verticalCenter
                source: backend.iconUrl; sourceSize.width: 40; sourceSize.height: 40; smooth: true; visible: source != ""
            }
            AppText { x: titleIcon.visible ? 46 : 16; anchors.verticalCenter: parent.verticalCenter; text: window.title; color: window.secondary; font.pixelSize: 13; font.weight: Font.DemiBold }
            Row {
                anchors.right: parent.right; anchors.rightMargin: 1; anchors.top: parent.top; anchors.topMargin: 1
                Repeater {
                    model: ["minimize", "maximize", "close"]
                    delegate: Rectangle {
                        width: 46; height: 44
                        color: winMouse.containsMouse ? (index === 2 ? "#c42b3b" : "#162a3c") : "transparent"
                        Icon { anchors.centerIn: parent; name: modelData; size: 16; weight: 1.4; tint: winMouse.containsMouse && index === 2 ? "#ffffff" : window.secondary }
                        MouseArea {
                            id: winMouse; anchors.fill: parent; hoverEnabled: true
                            onClicked: {
                                if (index === 0) window.showMinimized()
                                else if (index === 1) window.visibility === Window.Maximized ? window.showNormal() : window.showMaximized()
                                else backend.hideWindow()
                            }
                        }
                    }
                }
            }
        }

        RowLayout {
            anchors.left: parent.left; anchors.right: parent.right
            anchors.top: titleBar.bottom; anchors.bottom: footer.top
            anchors.leftMargin: 14; anchors.rightMargin: 14; anchors.bottomMargin: 14; spacing: 14

            // -------------------------------------------------------- charge
            Panel {
                Layout.preferredWidth: 330; Layout.fillHeight: true
                clip: true
                Rectangle {
                    anchors.fill: parent; anchors.margins: 1; radius: parent.radius - 1
                    gradient: Gradient {
                        GradientStop { position: 0; color: "#143152" }
                        GradientStop { position: 0.55; color: "#0c1b2b" }
                        GradientStop { position: 1; color: "#0a1622" }
                    }
                }
                Item {
                    id: hero
                    anchors.top: parent.top; anchors.topMargin: 14
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 220; height: Math.max(120, Math.min(220, parent.height - 400))
                    opacity: window.v.connected ? 1 : 0.4
                    Behavior on opacity { NumberAnimation { duration: 250 } }
                    Image {
                        anchors.fill: parent; source: backend.heroUrl; visible: source != ""
                        fillMode: Image.PreserveAspectFit; smooth: true; mipmap: true
                    }
                    Icon { anchors.centerIn: parent; visible: backend.heroUrl === ""; name: "headset"; size: Math.min(parent.height, 150); weight: 1.5; tint: "#8cc4f8" }
                }

                Item {
                    id: gauge
                    width: 196; height: 196
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.top: hero.bottom; anchors.topMargin: -18
                    readonly property color tone: window.levelColor(window.v.level)
                    property real shown: Math.max(0, window.v.level)
                    Behavior on shown { NumberAnimation { duration: 600; easing.type: Easing.OutCubic } }
                    Rectangle { anchors.fill: parent; anchors.margins: 6; radius: width / 2; color: "#09151f" }
                    Shape {
                        anchors.fill: parent
                        preferredRendererType: Shape.CurveRenderer
                        ShapePath {
                            strokeColor: "#1b3145"; strokeWidth: 12; fillColor: "transparent"; capStyle: ShapePath.FlatCap
                            PathAngleArc { centerX: 98; centerY: 98; radiusX: 86; radiusY: 86; startAngle: 0; sweepAngle: 360 }
                        }
                        ShapePath {
                            strokeColor: gauge.shown > 0 ? gauge.tone : "transparent"; strokeWidth: 12; fillColor: "transparent"; capStyle: ShapePath.RoundCap
                            PathAngleArc { centerX: 98; centerY: 98; radiusX: 86; radiusY: 86; startAngle: -90; sweepAngle: Math.max(0.01, 3.6 * gauge.shown) }
                        }
                    }
                    Column {
                        anchors.centerIn: parent; spacing: 0
                        AppText {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: window.v.level < 0 ? "—" : window.v.level + "%"
                            font.pixelSize: 54; font.weight: Font.DemiBold
                            color: window.v.level < 0 ? window.faint : window.primary
                        }
                        AppText {
                            anchors.horizontalCenter: parent.horizontalCenter
                            visible: window.v.quality !== "none"
                            text: window.v.quality === "exact" ? "точно" : "оценка"
                            color: window.v.quality === "exact" ? window.green : window.secondary
                            font.pixelSize: 13; font.weight: Font.DemiBold
                        }
                    }
                }

                Column {
                    anchors.top: gauge.bottom; anchors.topMargin: 14
                    anchors.left: parent.left; anchors.right: parent.right; anchors.margins: 18
                    spacing: 4
                    AppText { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: window.v.battery_state; color: gauge.tone; font.pixelSize: 17; font.weight: Font.DemiBold }
                    AppText { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: window.v.battery_detail; color: window.secondary; font.pixelSize: 13; wrapMode: Text.WordWrap }
                }

                Rectangle {
                    anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 16
                    height: 54; radius: 12; color: "#0e1d2b"; border.color: "#1c3246"
                    Rectangle { id: linkDot; x: 16; anchors.verticalCenter: parent.verticalCenter; width: 10; height: 10; radius: 5; color: window.statusColor(window.v.status_kind) }
                    Column {
                        anchors.left: linkDot.right; anchors.leftMargin: 12; anchors.right: parent.right; anchors.rightMargin: 12
                        anchors.verticalCenter: parent.verticalCenter; spacing: 1
                        AppText { text: window.v.status_title; font.pixelSize: 14; font.weight: Font.DemiBold }
                        AppText { width: parent.width; text: window.v.status_short; color: window.secondary; font.pixelSize: 12; elide: Text.ElideRight }
                    }
                }
            }

            // -------------------------------------------------------- details
            Panel {
                Layout.fillWidth: true; Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 16; spacing: 12

                    RowLayout {
                        Layout.fillWidth: true; spacing: 12
                        Column {
                            Layout.fillWidth: true; spacing: 0
                            AppText { text: "DP-HS-1015"; font.pixelSize: 28; font.weight: Font.Bold }
                            AppText { text: "Заряд и связь беспроводной гарнитуры"; color: window.secondary; font.pixelSize: 13 }
                        }
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: 3; rowSpacing: 10; columnSpacing: 10
                        InfoCard { icon: "link"; caption: "Связь"; value: window.v.mode_value; detail: window.v.mode_detail; accent: window.v.connected ? window.blue : window.faint; dim: !window.v.connected }
                        InfoCard { icon: "clock"; caption: "Точный замер"; value: window.v.exact_value; detail: window.v.exact_detail; accent: window.v.exact_fresh ? window.green : window.secondary }
                        InfoCard { icon: "hourglass"; caption: "Осталось"; value: window.v.remaining_value; detail: window.v.remaining_detail; dim: window.v.remaining_value === "—" }
                        InfoCard { icon: "trend"; caption: "Расход"; value: window.v.rate_value; detail: window.v.rate_detail; dim: window.v.rate_value === "—" }
                        InfoCard { icon: "dongle"; caption: "USB-донгл"; value: window.v.dongle_value; detail: window.v.dongle_detail; accent: window.v.dongle_ok ? window.blue : window.amber; dim: !window.v.dongle_ok }
                        InfoCard { icon: "bluetooth"; caption: "Bluetooth"; value: window.v.bt_value; detail: window.v.bt_detail; accent: window.v.bt_ok ? window.blue : window.faint; dim: !window.v.bt_ok }
                    }

                    RowLayout {
                        Layout.fillWidth: true; spacing: 10
                        ActionButton { Layout.preferredWidth: 200; text: "Запросить заряд"; icon: "bolt"; primaryAction: true; onClicked: { toast.show("Запрашиваю заряд…"); backend.exactNow() } }
                        ActionButton { Layout.preferredWidth: 180; text: "Открыть журнал"; icon: "doc"; onClicked: backend.openDiagnostics() }
                        AppText {
                            id: toast
                            Layout.fillWidth: true
                            color: window.secondary; font.pixelSize: 12; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                            opacity: 0
                            function show(message) { text = message; opacity = 1; toastTimer.restart() }
                            Behavior on opacity { NumberAnimation { duration: 200 } }
                            Timer { id: toastTimer; interval: 9000; onTriggered: toast.opacity = 0 }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumHeight: 150
                        radius: 12; color: "#0b1824"; border.color: "#182c3d"; clip: true
                        Row {
                            x: 14; y: 13; spacing: 8
                            Icon { name: "chart"; size: 16; tint: window.blue; anchors.verticalCenter: parent.verticalCenter }
                            AppText { text: "История заряда"; font.pixelSize: 14; font.weight: Font.DemiBold }
                        }
                        Row {
                            anchors.right: parent.right; anchors.rightMargin: 12; y: 9; spacing: 6
                            RangeButton { text: "1 ч"; hours: 1 }
                            RangeButton { text: "12 ч"; hours: 12 }
                            RangeButton { text: "24 ч"; hours: 24 }
                            RangeButton { text: "3 дня"; hours: 72 }
                        }
                        Canvas {
                            id: chart
                            anchors.fill: parent
                            anchors.leftMargin: 14; anchors.rightMargin: 14; anchors.topMargin: 48; anchors.bottomMargin: 10
                            property var points: window.v.history || []
                            property int hours: backend.historyRangeHours
                            onPointsChanged: requestPaint()
                            onHoursChanged: requestPaint()
                            onWidthChanged: requestPaint(); onHeightChanged: requestPaint()
                            onPaint: {
                                var ctx = getContext("2d"); ctx.reset();
                                var w = width, h = height; if (w <= 0 || h <= 0) return;
                                var left = 38, right = w - 8, top = 6, bottom = h - 22;
                                var plotW = Math.max(1, right - left), plotH = Math.max(1, bottom - top);
                                ctx.lineWidth = 1; ctx.font = "11px 'Segoe UI'"; ctx.textBaseline = "middle";
                                for (var g = 0; g <= 4; g++) {
                                    var gy = Math.round(top + g * plotH / 4) + 0.5;
                                    ctx.strokeStyle = g === 4 ? "#27405a" : "#172b3d";
                                    ctx.beginPath(); ctx.moveTo(left, gy); ctx.lineTo(right, gy); ctx.stroke();
                                    ctx.fillStyle = "#5b7690"; ctx.textAlign = "right";
                                    ctx.fillText((100 - g * 25) + "%", left - 8, gy);
                                }
                                // Time axis: the range always ends now.
                                var ticks = 4, now = new Date();
                                ctx.textBaseline = "alphabetic";
                                for (var t = 0; t <= ticks; t++) {
                                    var tx = left + t * plotW / ticks;
                                    var when = new Date(now.getTime() - (ticks - t) * hours * 3600000 / ticks);
                                    var hh = ("0" + when.getHours()).slice(-2) + ":" + ("0" + when.getMinutes()).slice(-2);
                                    var label = hours > 24 ? ("0" + when.getDate()).slice(-2) + "." + ("0" + (when.getMonth() + 1)).slice(-2) + " " + hh : hh;
                                    if (t === ticks) label = "сейчас";
                                    ctx.textAlign = t === 0 ? "left" : (t === ticks ? "right" : "center");
                                    ctx.fillStyle = "#5b7690"; ctx.fillText(label, tx, h - 4);
                                }
                                var count = points ? points.length : 0;
                                if (count < 1) return;
                                function px(i) { return left + points[i].position * plotW }
                                function py(i) { return top + (1 - points[i].level / 100) * plotH }
                                // Split the series where the headset was away, so a long
                                // gap is not drawn as if the charge had been measured there.
                                var runs = [[0]];
                                for (var n = 1; n < count; n++) {
                                    if (points[n].position - points[n - 1].position > 0.06) runs.push([n]);
                                    else runs[runs.length - 1].push(n);
                                }
                                var fill = ctx.createLinearGradient(0, top, 0, bottom);
                                fill.addColorStop(0, "rgba(66,224,127,0.22)"); fill.addColorStop(1, "rgba(66,224,127,0.02)");
                                ctx.lineJoin = "round"; ctx.lineCap = "round";
                                for (var r = 0; r < runs.length; r++) {
                                    var run = runs[r], first = run[0], last = run[run.length - 1];
                                    if (run.length > 1) {
                                        ctx.fillStyle = fill; ctx.beginPath(); ctx.moveTo(px(first), bottom);
                                        for (var f = 0; f < run.length; f++) ctx.lineTo(px(run[f]), py(run[f]));
                                        ctx.lineTo(px(last), bottom); ctx.closePath(); ctx.fill();
                                        ctx.strokeStyle = "#42e07f"; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(px(first), py(first));
                                        for (var i = 1; i < run.length; i++) ctx.lineTo(px(run[i]), py(run[i]));
                                        ctx.stroke();
                                    } else {
                                        ctx.fillStyle = "#42e07f"; ctx.beginPath(); ctx.arc(px(first), py(first), 2.5, 0, Math.PI * 2); ctx.fill();
                                    }
                                    if (r > 0) {
                                        var prev = runs[r - 1][runs[r - 1].length - 1];
                                        ctx.strokeStyle = "rgba(66,224,127,0.35)"; ctx.lineWidth = 1; ctx.setLineDash([3, 4]);
                                        ctx.beginPath(); ctx.moveTo(px(prev), py(prev)); ctx.lineTo(px(first), py(first)); ctx.stroke();
                                        ctx.setLineDash([]);
                                    }
                                }
                                if (count <= 24) {
                                    ctx.fillStyle = "#42e07f";
                                    for (var j = 0; j < count; j++) { ctx.beginPath(); ctx.arc(px(j), py(j), 2.5, 0, Math.PI * 2); ctx.fill(); }
                                }
                                var lx = px(count - 1), ly = py(count - 1);
                                ctx.fillStyle = "#0b1824"; ctx.beginPath(); ctx.arc(lx, ly, 6, 0, Math.PI * 2); ctx.fill();
                                ctx.fillStyle = "#42e07f"; ctx.beginPath(); ctx.arc(lx, ly, 4, 0, Math.PI * 2); ctx.fill();
                            }
                        }
                        AppText {
                            anchors.centerIn: parent; anchors.verticalCenterOffset: 14
                            visible: !window.v.history || window.v.history.length === 0
                            text: "За этот период точных замеров нет"
                            color: window.faint; font.pixelSize: 13
                        }
                    }
                }
            }
        }

        // ---------------------------------------------------------------- footer
        Item {
            id: footer
            height: 50; anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
            Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.leftMargin: 1; anchors.rightMargin: 1; height: 1; color: window.line }
            Row {
                x: 20; anchors.verticalCenter: parent.verticalCenter; spacing: 12
                Rectangle {
                    id: autoSwitch
                    width: 40; height: 22; radius: 11; anchors.verticalCenter: parent.verticalCenter
                    activeFocusOnTab: true
                    color: backend.autostart ? window.blue : "#1b2f42"
                    border.width: activeFocus ? 2 : 1
                    border.color: activeFocus ? "#9fd0ff" : (backend.autostart ? "#5aaeff" : "#2a445b")
                    Behavior on color { ColorAnimation { duration: 150 } }
                    Rectangle {
                        width: 16; height: 16; radius: 8; y: 3; color: "#ffffff"
                        x: backend.autostart ? 21 : 3
                        Behavior on x { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
                    }
                    Keys.onSpacePressed: backend.setAutostart(!backend.autostart)
                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: backend.setAutostart(!backend.autostart) }
                }
                AppText { anchors.verticalCenter: parent.verticalCenter; text: "Запускать вместе с Windows"; font.pixelSize: 13 }
            }
            AppText {
                anchors.right: parent.right; anchors.rightMargin: 20; anchors.verticalCenter: parent.verticalCenter
                text: "Число в трее показывает заряд, зелёная точка рядом — замер свежий"
                color: window.faint; font.pixelSize: 12
            }
        }

        // Resize grip: a frameless window has no system border to drag.
        MouseArea {
            width: 14; height: 14; anchors.right: parent.right; anchors.bottom: parent.bottom
            cursorShape: Qt.SizeFDiagCursor
            onPressed: window.startSystemResize(Qt.RightEdge | Qt.BottomEdge)
        }
    }

    Connections {
        target: backend
        function onRequestShow() { window.show(); window.raise(); window.requestActivate() }
        function onRequestHide() { window.hide() }
        function onNotification(message) { toast.show(message) }
    }
    Component.onCompleted: backend.windowReady()
}
