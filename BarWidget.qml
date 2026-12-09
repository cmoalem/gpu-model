import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// One GPU, one engine at a time (`gpu-model`). The bar shows which engine is
// answering; the popup lists them all and switches.
BarWidget {
  id: root
  moduleName: "chafik.gpu-models"

  // md-memory, md-circle, md-circle_outline
  readonly property string glyph: "\u{f035b}"
  readonly property string dotOn: "\u{f0765}"
  readonly property string dotOff: "\u{f0766}"

  // Odd rhythm: `parsed` is replaced whole on every poll, which re-runs every
  // binding below it.
  property var parsed: ({ toggles: {}, gpu: "" })
  property bool reachable: true
  property string statusError: ""
  // The ids the API on the configured port lists, most specific first, and its
  // HTTP code.
  property var apiIds: []
  property string apiCode: ""
  property bool popupOpen: false
  property string actionId: ""
  property string actionError: ""
  property bool confirmingStop: false
  // Where the keyboard cursor sits: 0..rows-1 are the engines, then Refresh,
  // then Sync picker, then Stop all (only while it is on offer).
  property int cursor: 0

  // Picker naming comes from `picker-refresh --ids` on THIS machine — the same
  // ledger the Hermes Desktop picker is written from, so a row here and a row
  // there can never carry different names. Empty until the first read (and on a
  // box without Hermes): rows then fall back to Model.js / the CLI's help text.
  property var pickerIds: ({})
  property bool pickerAvailable: true
  // One line of feedback from the last "Sync picker" run.
  property string pickerNote: ""
  property bool syncBusy: false

  // Which machine holds the card: empty or "local" runs gpu-model here (the box
  // itself), any other value is reached over ssh. Set per bar entry in shell.json:
  //   omarchy bar set chafik.gpu-models box gpu-box
  readonly property string box: String(root.setting("box", ""))
  property string localName: ""
  readonly property bool local: root.box === "" || root.box === "local"
    || (root.localName !== "" && root.box.toLowerCase() === root.localName.toLowerCase())
  readonly property string boxName: root.local ? (root.localName || "local") : root.box
  // The port every engine serves its OpenAI-compatible API on.
  readonly property int port: Number(root.setting("port", 8888))
  readonly property string baseUrl: "http://" + (root.local ? "127.0.0.1" : root.box) + ":" + root.port

  readonly property bool busy: actionProc.running
  readonly property bool up: root.live !== ""
  // 401 means an engine is up but wants its key: up all the same.
  readonly property bool answering: root.apiCode === "200" || root.apiCode === "401"
  readonly property string served: root.apiIds.length > 0 ? String(root.apiIds[0]) : ""
  readonly property string gpuLine: String(root.parsed.gpu || "")
  readonly property string live: {
    var states = root.parsed.toggles || ({})
    for (var id in states)
      if (states[id].state === "active" || states[id].state === "activating") return id
    return ""
  }
  readonly property string errorText: root.actionError !== "" ? root.actionError : root.statusError

  readonly property bool canStop: root.up || root.busy
  readonly property int refreshIndex: root.rows.length
  readonly property int syncIndex: root.rows.length + 1
  readonly property int stopIndex: root.rows.length + 2
  readonly property int focusableCount: root.rows.length + (root.canStop ? 3 : 2)

  // What `gpu-model --help` says each toggle is, so a toggle added to or taken
  // out of the script reflects here with no edit to this file. Empty until the
  // first fetch; the rows fall back to Model.js meanwhile.
  property var catalog: ({})

  // The toggle list as the box reports it, named from Model.js where this file
  // knows a toggle and from the CLI's own help otherwise. A toggle the box no
  // longer reports is dropped as soon as a status has arrived.
  readonly property var rows: {
    var states = root.parsed.toggles || ({})
    var cat = root.catalog || ({})
    var answered = Object.keys(states).length > 0
    var order = []
    var seen = ({})
    var id, i, pid, pentry

    for (id in cat) if (!seen[id]) { seen[id] = true; order.push(id) }
    for (id in states) if (!seen[id]) { seen[id] = true; order.push(id) }
    for (i = 0; i < Model.toggles.length; i++) if (!seen[Model.toggles[i].id]) { seen[Model.toggles[i].id] = true; order.push(Model.toggles[i].id) }

    var out = []
    for (i = 0; i < order.length; i++) {
      id = order[i]
      var known = Model.byId(id)
      var help = cat[id]
      var st = states[id]
      if (st === undefined && answered && !help) continue
      // Naming is the picker's naming whether or not the picker currently
      // lists the arm (a disabled arm still has a name in both surfaces).
      pentry = root.pickerIds[id]
      pid = (pentry && String(pentry.id || "") !== "") ? String(pentry.id) : ""
      out.push({
        id: id,
        label: Model.pickerLabel(pid) || (known && known.label) || id,
        model: pid || (help && help.model) || (known && known.model) || "",
        note: (help && help.info) || (known && known.note) || "",
        state: st ? String(st.state) : ""
      })
    }
    return out
  }

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  // `omarchy-shell chafik.gpu-models toggle` (or a keybinding) opens it
  // without the pointer.
  ShellIpc {
    target: "chafik.gpu-models"

    function open(): void { root.broadcast("openPopup") }
    function close(): void { root.broadcast("close") }
    function toggle(): void { root.broadcast("togglePopup") }
    function refresh(): void { root.broadcast("refresh") }
    // Rewrite the Hermes picker row from the box's inventory (idempotent).
    // Broadcast, like open/close: the drawn card can be a different instance
    // from the one that owns this handler, and a direct call would update a copy
    // nobody sees (the note then never appears on screen).
    function sync(): void { root.broadcast("syncPicker") }
    function use(engine: string): void { root.switchTo(engine) }
    // What the card currently believes the toggles are — the quickest way to
    // see a gpu-model change land without opening the card.
    function ids(): string { return root.rows.map(function(r) { return r.id }).join(" ") }
    // Transport and what the card is showing, for checking a box without
    // looking at its screen.
    function state(): string {
      return (root.local ? "local" : "remote " + root.box)
        + " live=" + (root.live || "-")
        + " serving=" + (root.served || "-")
        + " gpu=" + (root.gpuLine || "-")
        + " picker=" + (root.pickerAvailable
            ? Object.keys(root.pickerIds).length + " ids" + (root.pickerNote ? " \u00b7 " + root.pickerNote : "")
            : "not installed")
    }
    function setEngine(engine: string): void { root.switchTo(engine) }
  }

  readonly property string tooltip: {
    if (!root.reachable) return strings.t("tooltipUnreachable").arg(root.boxName)
    if (root.up) return strings.t("tooltipUp").arg(root.boxName).arg(root.live).arg(root.gpuLine)
    return strings.t("tooltipIdle").arg(root.boxName)
  }

  function close() { popupOpen = false }

  // gpu-model args, prefixed with the ssh hop only when the box is another
  // machine. countMax keeps a long model load from dropping the connection.
  function boxCommand(args, countMax) {
    if (root.local) return args
    return ["ssh",
      "-o", "BatchMode=yes", "-o", "ConnectTimeout=4",
      "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=" + (countMax || 3),
      root.box].concat(args)
  }

  FileView {
    path: "/etc/hostname"
    onLoaded: root.localName = String(text()).replace(/\s+$/, "")
  }

  function refresh() {
    if (!statusProc.running) statusProc.running = true
    root.readCatalog()
    if (root.popupOpen) root.readPickerIds()
  }

  function probe() {
    if (probeProc.running) return
    probeProc.running = true
  }

  function openPopup() {
    popupOpen = true
    confirmingStop = false
    cursor = Math.max(0, root.liveIndex())
    root.readCatalog()
    root.readPickerIds()
    refresh()
    probe()
  }

  // Re-reads the CLI's own toggle table. Cheap, and only on open or refresh, so
  // editing gpu-model never leaves the card out of date for long.
  function readCatalog() {
    if (catalogProc.running) return
    catalogProc.running = true
  }

  function liveIndex() {
    for (var i = 0; i < root.rows.length; i++)
      if (String(root.rows[i].id) === root.live) return i
    return 0
  }

  // Wraps at both ends, so one key never dead-ends the cursor.
  function moveCursor(delta) {
    var count = root.focusableCount
    if (count <= 0) return
    var next = root.cursor + delta
    while (next < 0) next += count
    while (next >= count) next -= count
    root.cursor = next
  }

  function activateCursor() {
    if (root.busy) return
    var at = Math.max(0, Math.min(root.cursor, root.focusableCount - 1))
    if (at < root.rows.length) root.switchTo(String(root.rows[at].id))
    else if (at === root.refreshIndex) { root.refresh(); root.probe() }
    else if (at === root.syncIndex) root.syncPicker()
    else root.stopAll()
  }

  function togglePopup() {
    if (popupOpen) close()
    else openPopup()
  }

  function switchTo(id) {
    if (root.busy || !id || id === root.live) return
    actionError = ""
    confirmingStop = false
    actionId = id
    actionProc.command = root.boxCommand(["gpu-model", id], 60)
    actionProc.running = true
  }

  function stopAll() {
    if (root.busy) return
    if (!confirmingStop) { confirmingStop = true; return }
    actionError = ""
    confirmingStop = false
    actionId = "stop"
    actionProc.command = root.boxCommand(["gpu-model", "stop"], 60)
    actionProc.running = true
  }

  // The picker ids this machine's Hermes lists — read from the same ledger the
  // Desktop picker is generated from. Local on purpose: the picker is a Hermes
  // thing, not a thing on the GPU box.
  function readPickerIds() {
    if (pickerProc.running) return
    pickerProc.running = true
  }

  // Rewrite the Hermes picker from the box's own inventory. Idempotent and
  // backed up by the script; runs here (the picker list is this machine's).
  function syncPicker() {
    if (root.busy || root.syncBusy) return
    root.pickerNote = ""
    root.syncBusy = true
    syncProc.command = root.local
      ? ["picker-refresh", "--local", "--json"]
      : ["picker-refresh", "--host", root.box, "--json"]
    syncProc.running = true
  }

  // Which engine is live, from the box itself rather than the API, so this
  // still answers when an engine is up but not yet serving.
  Process {
    id: statusProc
    command: root.boxCommand(["gpu-model", "status"], 3)
    stdout: StdioCollector { id: statusOut; waitForEnd: true }
    stderr: StdioCollector { id: statusErr; waitForEnd: true }
    onExited: function(exitCode) {
      var text = String(statusOut.text || "")
      if (exitCode === 0 && text.indexOf("since") !== -1) {
        root.reachable = true
        root.statusError = ""
        root.parsed = Model.parseStatus(text)
        return
      }
      root.reachable = false
      var err = String(statusErr.text || "").replace(/^\s+|\s+$/g, "")
      root.statusError = err !== "" ? err.split("\n")[0] : "gpu-model status: exit " + exitCode
    }
  }

  Process {
    id: catalogProc
    command: root.boxCommand(["gpu-model", "--help"], 3)
    stdout: StdioCollector { id: catalogOut; waitForEnd: true }
    onExited: function(exitCode) {
      if (exitCode !== 0) return
      var parsed = Model.parseHelp(String(catalogOut.text || ""))
      if (Object.keys(parsed).length > 0) root.catalog = parsed
    }
  }

  // `picker-refresh --ids` is local, so it runs on every open without a hop and
  // a missing script (exit 127 on some other box) simply turns the rows back to
  // their CLI names.
  Process {
    id: pickerProc
    command: ["picker-refresh", "--ids"]
    stdout: StdioCollector { id: pickerOut; waitForEnd: true }
    onExited: function(exitCode) {
      var text = String(pickerOut.text || "")
      if (exitCode !== 0 || text.indexOf("{") < 0) {
        root.pickerAvailable = false
        root.pickerIds = ({})
        return
      }
      try {
        var json = JSON.parse(text)
        root.pickerAvailable = true
        root.pickerIds = json && json.toggles ? json.toggles : ({})
      } catch (e) {
        root.pickerAvailable = false
        root.pickerIds = ({})
      }
    }
  }

  // "Sync picker": rewrites providers.localmycube.models from the box's own
  // engines.conf + unit list, then re-reads the names it just wrote.
  Process {
    id: syncProc
    stdout: StdioCollector { id: syncOut; waitForEnd: true }
    stderr: StdioCollector { id: syncErr; waitForEnd: true }
    onExited: function(exitCode) {
      root.syncBusy = false
      var text = String(syncOut.text || "").replace(/\s+$/, "")
      var cut = text.lastIndexOf("\n")
      var line = cut >= 0 ? text.slice(cut + 1) : text
      var res = null
      try { res = JSON.parse(line) } catch (e) { res = null }
      if (!res) {
        var err = String(syncErr.text || "").replace(/^\s+|\s+$/g, "")
        root.pickerNote = err !== "" ? err.split("\n")[0]
          : (exitCode === 127 ? strings.t("pickerMissing") : "picker-refresh: exit " + exitCode)
        return
      }
      if (!res.ok) {
        root.pickerNote = strings.t("pickerFailed").arg(String(res.error || ("exit " + exitCode)))
        return
      }
      var added = (res.added || []).length
      var removed = (res.removed || []).length
      var bits = []
      if (added > 0) bits.push("+" + added)
      if (removed > 0) bits.push("\u2212" + removed)
      if (res.default_changed) bits.push(strings.t("pickerDefault"))
      root.pickerNote = bits.length === 0
        ? strings.t("pickerSynced").arg(res.count)
        : strings.t("pickerChanged").arg(bits.join(" ")).arg(res.count)
      root.readPickerIds()
    }
  }

  // What the API actually serves, to catch a toggle that came up as
  // something else. Only asked while the popup is out.
  Process {
    id: probeProc
    command: ["curl", "-s", "-m", "3", "-H", "Accept: application/json",
      "-w", "\n%{http_code}", root.baseUrl + "/v1/models"]
    stdout: StdioCollector { id: probeOut; waitForEnd: true }
    onExited: function(exitCode) {
      var text = String(probeOut.text || "")
      var cut = text.lastIndexOf("\n")
      var code = cut >= 0 ? text.slice(cut + 1).replace(/\s/g, "") : ""
      var body = cut >= 0 ? text.slice(0, cut) : text
      var ids = []
      if (exitCode === 0 && body !== "") {
        try {
          var json = JSON.parse(body)
          var data = json && json.data ? json.data : []
          // An alias entry repeats a model under a client-facing id; the real
          // one has no alias_of.
          for (var pass = 0; pass < 2 && ids.length === 0; pass++)
            for (var i = 0; i < data.length && i < 16; i++) {
              var entry = data[i]
              if (!entry || !entry.id) continue
              if (pass === 0 && entry.alias_of) continue
              var id = String(entry.id).slice(0, 96)
              if (ids.indexOf(id) < 0) ids.push(id)
            }
        } catch (e) {
          ids = []
        }
      }
      root.apiIds = ids
      root.apiCode = code
    }
  }

  // A switch stops the other engines first, then loads: gpu-model returns only
  // when the new one answers, so this can hold for a couple of minutes.
  Process {
    id: actionProc
    stdout: StdioCollector { id: actionOut; waitForEnd: true }
    stderr: StdioCollector { id: actionErr; waitForEnd: true }
    onExited: function(exitCode) {
      if (exitCode !== 0) {
        var lines = String(actionErr.text || "").split("\n")
        var message = ""
        for (var i = 0; i < lines.length; i++)
          if (lines[i].replace(/\s/g, "") !== "") message = lines[i]
        root.actionError = message !== "" ? message : "gpu-model: exit " + exitCode
      }
      root.actionId = ""
      root.confirmingStop = false
      root.refresh()
      root.probe()
    }
  }

  Timer {
    interval: root.popupOpen ? 5000 : 15000
    running: true
    repeat: true
    triggeredOnStart: true
    onTriggered: {
      root.refresh()
      if (root.popupOpen) root.probe()
    }
  }

  Component.onCompleted: root.readPickerIds()

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.glyph
    labelText: root.up ? root.live : ""
    slotSize: Style.bar.iconSlot
    dimmed: !root.up
    tooltipText: root.tooltip
    pressFeedbackButtons: Qt.LeftButton
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) {
        root.refresh()
        root.probe()
      } else if (mouseButton === Qt.MiddleButton) {
        root.close()
      } else if (root.popupOpen) {
        root.close()
      } else {
        root.openPopup()
      }
    }
  }

  // KeyboardPanel rather than PopupCard: it primes the surface for keyboard
  // focus, so the arrows and Return reach PanelKeyCatcher below.
  KeyboardPanel {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    focusTarget: keys
    contentWidth: popup.fittedContentWidth(Style.space(332))
    contentHeight: popup.fittedContentHeight(column.implicitHeight)

    PanelKeyCatcher {
      id: keys
      anchors.fill: parent
      onMoveRequested: function(dx, dy) { if (dy !== 0) root.moveCursor(dy) }
      onActivateRequested: root.activateCursor()
      onCloseRequested: root.close()
      onTextKey: function(text, modifiers) { if (text === "r" || text === "R") { root.refresh(); root.probe() } }

    Column {
      id: column
      anchors.fill: parent
      spacing: Style.space(8)

      Item {
        width: parent.width
        height: Math.max(headerGlyph.implicitHeight, header.implicitHeight)

        Text {
          id: headerGlyph
          textFormat: Text.PlainText
          text: root.glyph
          color: root.up ? Commons.Color.accent : Util.alpha(Commons.Color.popups.text, 0.45)
          font.family: Style.font.family
          font.pixelSize: Style.font.display
          anchors.left: parent.left
          anchors.verticalCenter: parent.verticalCenter
        }

        Column {
          id: header
          anchors.left: headerGlyph.right
          anchors.leftMargin: Style.space(10)
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          spacing: Style.space(1)

          Text {
            width: parent.width
            textFormat: Text.PlainText
            text: strings.t("title").arg(root.boxName)
            color: Commons.Color.popups.text
            font.family: Style.font.family
            font.pixelSize: Style.font.subtitle
            font.bold: true
            elide: Text.ElideRight
          }
          Text {
            width: parent.width
            textFormat: Text.PlainText
            text: root.served !== "" ? strings.t("serving").arg(root.served)
              : root.answering ? strings.t("serving").arg(root.live)
              : root.up ? strings.t("startingEngine").arg(root.live)
              : (root.reachable ? strings.t("idle") : strings.t("unreachable").arg(root.boxName))
            color: Util.alpha(Commons.Color.popups.text, 0.58)
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
            elide: Text.ElideRight
          }
          Text {
            width: parent.width
            visible: text !== ""
            textFormat: Text.PlainText
            text: root.gpuLine
            color: Util.alpha(Commons.Color.popups.text, 0.58)
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
            elide: Text.ElideRight
          }
        }
      }

      Rectangle {
        width: parent.width
        height: 1
        color: Util.alpha(Commons.Color.popups.text, 0.12)
      }

      Repeater {
        model: root.rows

        delegate: Item {
          id: rowItem
          width: column.width
          height: Style.space(38)

          readonly property string engineState: String(modelData.state || "")
          readonly property bool live: rowItem.engineState === "active" || rowItem.engineState === "activating"
          readonly property bool target: root.busy && root.actionId === String(modelData.id)
          readonly property bool hovered: rowMouse.containsMouse && !root.busy
          readonly property bool highlighted: index === root.cursor

          Rectangle {
            anchors.fill: parent
            radius: Style.cornerRadius
            color: rowItem.highlighted || rowItem.hovered ? Style.hoverFill : "transparent"
            Behavior on color {
              ColorAnimation { duration: Style.duration(120); easing.type: Easing.OutCubic }
            }
          }

          Text {
            id: rowDot
            textFormat: Text.PlainText
            text: rowItem.live ? root.dotOn : root.dotOff
            color: rowItem.live || rowItem.target ? Commons.Color.accent : Util.alpha(Commons.Color.popups.text, 0.38)
            font.family: Style.font.family
            font.pixelSize: Style.font.bodySmall
            anchors.left: parent.left
            anchors.leftMargin: Style.spacing.controlPaddingX
            anchors.verticalCenter: parent.verticalCenter
          }

          Column {
            anchors.left: rowDot.right
            anchors.leftMargin: Style.space(9)
            anchors.right: rowState.left
            anchors.rightMargin: Style.space(10)
            anchors.verticalCenter: parent.verticalCenter
            spacing: 0

            Text {
              width: parent.width
              textFormat: Text.PlainText
              text: String(modelData.label || modelData.id)
              color: Commons.Color.popups.text
              font.family: Style.font.family
              font.pixelSize: Style.font.body
              elide: Text.ElideRight
            }
            Text {
              width: parent.width
              visible: text !== ""
              textFormat: Text.PlainText
              text: String(modelData.model || "")
              color: Util.alpha(Commons.Color.popups.text, 0.5)
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
              elide: Text.ElideRight
            }
          }

          Text {
            id: rowState
            textFormat: Text.PlainText
            text: rowItem.target ? strings.t("starting")
              : rowItem.live ? (root.answering ? strings.t("running") : strings.t("starting"))
              : rowItem.engineState === "" ? ""
              : rowItem.engineState === "inactive" ? strings.t("stopped")
              : rowItem.engineState
            color: rowItem.live || rowItem.target ? Commons.Color.accent : Util.alpha(Commons.Color.popups.text, 0.42)
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
            anchors.right: parent.right
            anchors.rightMargin: Style.spacing.controlPaddingX
            anchors.verticalCenter: parent.verticalCenter
          }

          MouseArea {
            id: rowMouse
            anchors.fill: parent
            hoverEnabled: true
            enabled: !root.busy
            cursorShape: rowItem.live ? Qt.ArrowCursor : Qt.PointingHandCursor
            onEntered: root.cursor = index
            onClicked: {
              root.cursor = index
              root.switchTo(String(modelData.id))
            }
          }
        }
      }

      Rectangle {
        width: parent.width
        height: 1
        color: Util.alpha(Commons.Color.popups.text, 0.12)
      }

      Item {
        width: parent.width
        height: Math.max(refreshLabel.implicitHeight, stopLabel.implicitHeight) + Style.space(2)

        Text {
          id: refreshLabel
          textFormat: Text.PlainText
          text: strings.t("refresh")
          color: root.cursor === root.refreshIndex || refreshMouse.containsMouse
            ? Commons.Color.accent : Util.alpha(Commons.Color.popups.text, 0.6)
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
          anchors.left: parent.left
          anchors.leftMargin: Style.spacing.controlPaddingX
          anchors.verticalCenter: parent.verticalCenter

          MouseArea {
            id: refreshMouse
            anchors.fill: parent
            anchors.margins: -Style.space(6)
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onEntered: root.cursor = root.refreshIndex
            onClicked: {
              root.cursor = root.refreshIndex
              root.refresh()
              root.probe()
            }
          }
        }

        Text {
          id: syncLabel
          textFormat: Text.PlainText
          visible: root.pickerAvailable
          text: root.syncBusy ? strings.t("syncing") : strings.t("syncPicker")
          color: root.cursor === root.syncIndex || syncMouse.containsMouse
            ? Commons.Color.accent : Util.alpha(Commons.Color.popups.text, 0.6)
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
          anchors.left: refreshLabel.right
          anchors.leftMargin: Style.space(14)
          anchors.verticalCenter: parent.verticalCenter

          MouseArea {
            id: syncMouse
            anchors.fill: parent
            anchors.margins: -Style.space(6)
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onEntered: root.cursor = root.syncIndex
            onClicked: {
              root.cursor = root.syncIndex
              root.syncPicker()
            }
          }
        }

        Text {
          id: stopLabel
          textFormat: Text.PlainText
          visible: root.canStop
          text: root.confirmingStop ? strings.t("stopConfirm") : strings.t("stopAll")
          color: root.confirmingStop ? Commons.Color.urgent
            : root.cursor === root.stopIndex || stopMouse.containsMouse ? Commons.Color.urgent
            : Util.alpha(Commons.Color.popups.text, 0.6)
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
          anchors.right: parent.right
          anchors.rightMargin: Style.spacing.controlPaddingX
          anchors.verticalCenter: parent.verticalCenter

          MouseArea {
            id: stopMouse
            anchors.fill: parent
            anchors.margins: -Style.space(6)
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onEntered: root.cursor = root.stopIndex
            onClicked: {
              root.cursor = root.stopIndex
              root.stopAll()
            }
          }
        }
      }

      // The panel sizes itself when it opens, so this line is reserved rather
      // than appearing later: a note typed after the card is up would land
      // outside its height. A space keeps the slot when there is nothing to say.
      Text {
        width: parent.width
        visible: root.pickerAvailable
        textFormat: Text.PlainText
        text: root.pickerNote !== "" ? root.pickerNote : " "
        color: Util.alpha(Commons.Color.popups.text, 0.62)
        wrapMode: Text.WordWrap
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
      }

      Text {
        width: parent.width
        visible: text !== ""
        textFormat: Text.PlainText
        text: root.errorText
        color: Commons.Color.urgent
        wrapMode: Text.WordWrap
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
      }

      Text {
        width: parent.width
        textFormat: Text.PlainText
        text: strings.t("hint")
        color: Util.alpha(Commons.Color.popups.text, 0.35)
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
      }
    }
    }
  }
}
