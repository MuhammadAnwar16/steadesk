"""Windows desktop control: UI Automation + win32 for apps and windows, PowerShell for the shell."""

from steadesk.orchestrator.desktop.config import BROWSER_NAMES, PROCESS_PER_MONITOR_DPI_AWARE
from steadesk.orchestrator.desktop.state import DesktopState, App, Status
from steadesk.auth.api_keys import env_without_secrets
from steadesk.safety.gui import Target
from steadesk.platform.base import BaseDesktop, ScreenSize
from steadesk.orchestrator.tree.state import BoundingBox
from steadesk.orchestrator.tree.inspector import Tree
from locale import getpreferredencoding
from contextlib import contextmanager
from markdownify import markdownify
from rapidfuzz import process, utils
from getpass import getuser
from psutil import Process
from time import sleep
import steadesk.uia as uia
import pyautogui as pg
import win32process
import subprocess
import win32gui
import win32con
import requests
import logging
import base64
import ctypes
import csv
import re
import os
import io

logger = logging.getLogger(__name__)

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(PROCESS_PER_MONITOR_DPI_AWARE)
except Exception:
    ctypes.windll.user32.SetProcessDPIAware()


pg.FAILSAFE=False
pg.PAUSE=0.0

class WindowsDesktop(BaseDesktop):
    shell_name = "PowerShell"
    primary_modifier = "ctrl"

    def __init__(self):
        super().__init__()
        self.encoding=getpreferredencoding()
        self.tree=Tree(self)

    # ── BaseDesktop hooks ────────────────────────────────────────────

    def get_screen_size(self)->ScreenSize:
        width, height = uia.GetScreenSize()
        return ScreenSize(width=width,height=height)

    def _wheel(self, direction, times):
        # pyautogui's Windows scroll sends raw wheel units; UIA sends whole notches.
        match direction:
            case 'up':
                uia.WheelUp(times)
            case 'down':
                uia.WheelDown(times)
            case 'left' | 'right':
                pg.keyDown('shift')
                try:
                    (uia.WheelUp if direction == 'left' else uia.WheelDown)(times)
                finally:
                    pg.keyUp('shift')

    # ── What is on screen (not yet tried on a real Windows PC) ──────────

    def windows(self):
        found = []

        def add(handle, _):
            if not win32gui.IsWindowVisible(handle) or win32gui.IsIconic(handle) or not win32gui.GetWindowText(handle):
                return
            left, top, right, bottom = win32gui.GetWindowRect(handle)
            if right > left and bottom > top:
                _, pid = win32process.GetWindowThreadProcessId(handle)
                found.append((pid, self._app_name(pid, handle), (left, top, right - left, bottom - top)))

        try:
            win32gui.EnumWindows(add, None)  # goes front to back
        except Exception as ex:
            logger.warning("Could not list the windows: %s", ex)
        return found

    def _app_name(self, pid, handle=None) -> str:
        try:
            name = Process(pid).name().removesuffix('.exe')
        except Exception:
            name = ''
        # Store apps all run inside this host; their title is the only name
        if handle and name.lower() == 'applicationframehost':
            return win32gui.GetWindowText(handle)
        return name

    def _describe(self, control) -> Target | None:
        roles = {'ButtonControl': 'button', 'SplitButtonControl': 'button', 'HyperlinkControl': 'link',
                 'MenuItemControl': 'menuitem', 'CheckBoxControl': 'checkbox', 'RadioButtonControl': 'radio',
                 'TabItemControl': 'tab', 'TextControl': 'text', 'EditControl': 'text', 'DocumentControl': 'text',
                 'ComboBoxControl': 'popup'}
        if control is None:
            return None
        window = self.get_window_element_from_element(control)
        node, role, label = control, '', ''
        for depth in range(4):
            if node is None:
                break
            found = roles.get(node.ControlTypeName, '')
            if found and found != 'text':
                role, label = found, node.Name or label
                break
            if depth == 0:
                role, label = found, node.Name or ''
            node = node.GetParentControl()
        return Target(app=self._app_name(control.ProcessId, window.NativeWindowHandle if window else None),
                      pid=control.ProcessId, role=role, label=label[:120], secure=bool(control.IsPassword))

    def inspect_point(self, x, y):
        try:
            return self._describe(uia.ControlFromPoint(x, y))
        except Exception as ex:
            logger.warning("Could not read what is under the pointer: %s", ex)
            return None

    def focused_target(self):
        try:
            return self._describe(uia.GetFocusedControl())
        except Exception as ex:
            logger.warning("Could not read what has the focus: %s", ex)
            return None

    def activate_pid(self, pid):
        handle = next((h for h in self._handles(pid)), None)
        if handle:
            self.bring_window_to_top(handle)
            sleep(0.3)

    def _handles(self, pid):
        found = []
        win32gui.EnumWindows(lambda h, _: found.append(h) if win32gui.IsWindowVisible(h)
                             and win32process.GetWindowThreadProcessId(h)[1] == pid else None, None)
        return found

    def get_clipboard(self)->str:
        return uia.GetClipboardText() or ''

    def set_clipboard(self, text:str)->None:
        uia.SetClipboardText(text)

    def running_app_names(self)->list[str]:
        return [app.name for app in self.get_apps()]

    def os_description(self)->str:
        return self.get_windows_version()

    def user_description(self)->str:
        return f"{getuser()} ({self.get_user_account_type()})"

    def display_scale(self)->float:
        return self.get_dpi_scaling()

    def switch_app(self,name:str)->tuple[str,int]:
        # Query windows now: desktop_state is only filled by the dormant get_state().
        apps={app.name:app for app in self.get_apps()}
        matched_app=process.extractOne(name,list(apps.keys()),score_cutoff=70,processor=utils.default_process)
        if matched_app is None:
            return (f'Application {name} not found.',1)
        app_name,*_=matched_app
        target_handle=apps[app_name].handle
        if uia.IsIconic(target_handle):
            uia.ShowWindow(target_handle, win32con.SW_RESTORE)
            return (f'{app_name} restored from minimized state.',0)
        self.bring_window_to_top(target_handle)
        return (f'Switched to {app_name} window.',0)

    def resize_app(self,size=None,loc=None)->tuple[str,int]:
        active_app=self.get_active_app()
        if active_app is None:
            return "No active app found",1
        if active_app.status==Status.MINIMIZED:
            return f"{active_app.name} is minimized",1
        if active_app.status==Status.MAXIMIZED:
            return f"{active_app.name} is maximized; restore it first",1
        app_control=uia.ControlFromHandle(active_app.handle)
        rect=app_control.BoundingRectangle
        x,y=loc if loc is not None else (rect.left,rect.top)
        width,height=size if size is not None else (rect.width(),rect.height())
        app_control.MoveWindow(x,y,width,height)
        return (f'{active_app.name} resized to {width}x{height} at {x},{y}.',0)

    def get_state(self,use_vision:bool=False)->DesktopState:
        sleep(0.1)

        # Enumerate root children ONCE — shared by get_apps and tree.get_state
        root = uia.GetRootControl()
        root_children = root.GetChildren()

        apps=self._get_apps_from_children(root_children)

        active_app=self.get_active_app(apps)
        if active_app is not None and (active_app in apps):
            apps.remove(active_app)

        logger.debug(f"Active app: {active_app}")
        logger.debug(f"Apps: {apps}")
        app_handles = {a.handle for a in apps}
        if active_app is not None:
            app_handles.add(active_app.handle)
        tree_state=self.tree.get_state(active_app, root_children=root_children, app_handles=app_handles)

        if use_vision:
            screenshot=self.tree.annotated_screenshot(tree_state.interactive_nodes)
        else:
            screenshot=None

        self.desktop_state=DesktopState(apps= apps,active_app=active_app,screenshot=screenshot,tree_state=tree_state)
        return self.desktop_state

    def get_window_element_from_element(self,element:uia.Control)->uia.Control|None:
        '''Give any element of the app and it will return the top level window element.'''
        while element is not None:
            # Check if handle is top-level AND the element is structurally a Window or Pane
            if uia.IsTopLevelWindow(element.NativeWindowHandle):
                if element.ControlTypeName in ['WindowControl', 'PaneControl']:
                    return element
            element = element.GetParentControl()
        return None

    def get_active_app(self,apps:list[App]=None)->App|None:
        try:
            handle=uia.GetForegroundWindow()
            for app in (apps if apps is not None else self.get_apps()):
                if app.handle!=handle:
                    continue
                return app
        except Exception as ex:
            logger.error(f"Error in get_active_app: {ex}")
        return None

    def get_app_status(self,control:uia.Control)->Status:
        if uia.IsIconic(control.NativeWindowHandle):
            return Status.MINIMIZED
        elif uia.IsZoomed(control.NativeWindowHandle):
            return Status.MAXIMIZED
        elif uia.IsWindowVisible(control.NativeWindowHandle):
            return Status.NORMAL
        else:
            return Status.HIDDEN

    def get_cursor_location(self)->tuple[int,int]:
        position=pg.position()
        return (position.x,position.y)

    def get_element_under_cursor(self)->uia.Control:
        return uia.ControlFromCursor()

    def get_apps_from_start_menu(self)->dict[str,str]:
        command='Get-StartApps | ConvertTo-Csv -NoTypeInformation'
        apps_info,_=self.execute_command(command)
        reader=csv.DictReader(io.StringIO(apps_info))
        return {row.get('Name').lower():row.get('AppID') for row in reader}

    def execute_command(self,command:str)->tuple[str,int]:
        try:
            encoded = base64.b64encode(command.encode("utf-16le")).decode("ascii")
            result = subprocess.run(
                ['powershell', '-NoProfile', '-EncodedCommand', encoded],
                capture_output=True,
                text=True,
                errors='ignore',
                timeout=25,
                cwd=os.path.expanduser(path='~'),
                env=env_without_secrets(),
            )
            stdout=result.stdout
            stderr=result.stderr
            return (stdout or stderr,result.returncode)
        except subprocess.TimeoutExpired:
            return ('Command execution timed out, Failed!', 1)
        except Exception:
            return ('Command execution failed', 1)

    def is_app_browser(self,node:uia.Control):
        '''Give any node of the app and it will return True if the app is a browser, False otherwise.'''
        process=Process(node.ProcessId)
        return process.name() in BROWSER_NAMES

    def get_default_language(self)->str:
        command="Get-Culture | Select-Object Name,DisplayName | ConvertTo-Csv -NoTypeInformation"
        response,_=self.execute_command(command)
        reader=csv.DictReader(io.StringIO(response))
        return "".join([row.get('DisplayName') for row in reader])

    def launch_app(self,name:str)->tuple[str,int]:
        apps_map=self.get_apps_from_start_menu()
        matched_app=process.extractOne(name,apps_map.keys(),score_cutoff=70,processor=utils.default_process)
        if matched_app is None:
            return (f'{name.title()} not found in start menu.',1)
        app_name,*_=matched_app
        appid=apps_map.get(app_name)
        if appid is None:
            return (f'{name.title()} not found in start menu.',1)
        if appid.lower().endswith('.exe'):
            response,status=self.execute_command(f'Start-Process "{appid}"')
        else:
            response,status=self.execute_command(f'Start-Process shell:AppsFolder\\{appid}')
        return response,status

    def bring_window_to_top(self,target_handle:int):
        foreground_handle=win32gui.GetForegroundWindow()
        if foreground_handle==target_handle:
            return
        foreground_thread,_=win32process.GetWindowThreadProcessId(foreground_handle)
        target_thread,_=win32process.GetWindowThreadProcessId(target_handle)
        try:
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
            win32process.AttachThreadInput(foreground_thread,target_thread,True)
            win32gui.SetForegroundWindow(target_handle)
            win32gui.BringWindowToTop(target_handle)
        except Exception as e:
            logger.error(f'Failed to bring window to top: {e}')
        finally:
            win32process.AttachThreadInput(foreground_thread,target_thread,False)

    def get_element_handle_from_label(self,label:int)->uia.Control:
        tree_state=self.desktop_state.tree_state
        element_node=tree_state.interactive_nodes[label]
        xpath=element_node.xpath
        element_handle=self.get_element_from_xpath(xpath)
        return element_handle

    def get_coordinates_from_label(self,label:int)->tuple[int,int]:
        element_handle=self.get_element_handle_from_label(label)
        bounding_rectangle=element_handle.BoundingRectangle
        return bounding_rectangle.xcenter(),bounding_rectangle.ycenter()

    def scrape(self,url:str)->str:
        response=requests.get(url,timeout=10)
        html=response.text
        content=markdownify(html=html)
        return content

    def get_app_from_element(self,element:uia.Control)->App|None:
        if element is None:
            return None
        top_window=element.GetTopLevelControl()
        if top_window is None:
            return None
        handle=top_window.NativeWindowHandle
        for app in self.get_apps():
            if app.handle==handle:
                return app
        return None

    def is_app_visible(self,app)->bool:
        is_minimized=self.get_app_status(app)!=Status.MINIMIZED
        size=app.bounding_box
        area=size.width*size.height
        is_overlay=self.is_overlay_app(app)
        return not is_overlay and is_minimized and area>10

    def is_overlay_app(self,element:uia.Control) -> bool:
        no_children = element.GetFirstChildControl() is None
        is_name = "Overlay" in element.Name.strip()
        return no_children or is_name

    def _get_apps_from_children(self, children: list) -> list[App]:
        """Build App list from pre-enumerated root children."""
        apps = []
        try:
            for depth, child in enumerate(children):
                if isinstance(child,(uia.WindowControl,uia.PaneControl)):
                    window_pattern=child.GetPattern(uia.PatternId.WindowPattern)
                    if (window_pattern is None):
                        continue
                    if window_pattern.CanMinimize and window_pattern.CanMaximize:
                        bounding_rect=child.BoundingRectangle
                        is_minimized=uia.IsIconic(child.NativeWindowHandle)
                        if bounding_rect.isempty() and not is_minimized:
                            continue
                        status = Status.MINIMIZED if is_minimized else self.get_app_status(child)
                        bounding_box=BoundingBox(
                            left=0 if is_minimized else bounding_rect.left,
                            top=0 if is_minimized else bounding_rect.top,
                            right=0 if is_minimized else bounding_rect.right,
                            bottom=0 if is_minimized else bounding_rect.bottom,
                            width=0 if is_minimized else bounding_rect.width(),
                            height=0 if is_minimized else bounding_rect.height()
                        )
                        apps.append(App(**{
                            "name":child.Name,
                            "runtime_id":tuple(child.GetRuntimeId()),
                            "depth":depth,
                            "status":status,
                            "bounding_box":bounding_box,
                            "handle":child.NativeWindowHandle,
                            "process_id":child.ProcessId,
                            "is_browser":self.is_app_browser(child)
                        }))
        except Exception as ex:
            logger.error(f"Error in _get_apps_from_children: {ex}")
        return apps

    def get_apps(self) -> list[App]:
        """Public method — enumerates root children itself."""
        desktop = uia.GetRootControl()
        children = desktop.GetChildren()
        return self._get_apps_from_children(children)

    def get_xpath_from_element(self,element:uia.Control):
        current=element
        if current is None:
            return ""
        path_parts=[]
        while current is not None:
            parent=current.GetParentControl()
            if parent is None:
                # we are at the root node
                path_parts.append(f'{current.ControlTypeName}')
                break
            children=parent.GetChildren()
            same_type_children=["-".join(map(lambda x:str(x),child.GetRuntimeId())) for child in children if child.ControlType==current.ControlType]
            index=same_type_children.index("-".join(map(lambda x:str(x),current.GetRuntimeId())))
            if same_type_children:
                path_parts.append(f'{current.ControlTypeName}[{index+1}]')
            else:
                path_parts.append(f'{current.ControlTypeName}')
            current=parent
        path_parts.reverse()
        xpath="/".join(path_parts)
        return xpath

    def get_element_from_xpath(self,xpath:str)->uia.Control:
        pattern = re.compile(r'(\w+)(?:\[(\d+)\])?')
        parts=xpath.split("/")
        root=uia.GetRootControl()
        element=root
        for part in parts[1:]:
            match=pattern.fullmatch(part)
            if match is None:
                continue
            control_type, index=match.groups()
            index=int(index) if index else None
            children=element.GetChildren()
            same_type_children=list(filter(lambda x:x.ControlTypeName==control_type,children))
            if index:
                element=same_type_children[index-1]
            else:
                element=same_type_children[0]
        return element

    def get_windows_version(self)->str:
        response,status=self.execute_command("(Get-CimInstance Win32_OperatingSystem).Caption")
        if status==0:
            return response.strip()
        return "Windows"

    def get_user_account_type(self)->str:
        response,status=self.execute_command("(Get-LocalUser -Name $env:USERNAME).PrincipalSource")
        return "Local Account" if response.strip()=='Local' else "Microsoft Account" if status==0 else "Local Account"

    def get_dpi_scaling(self):
        user32 = ctypes.windll.user32
        dpi = user32.GetDpiForSystem()
        return dpi / 96.0

    @contextmanager
    def auto_minimize(self):
        try:
            handle = uia.GetForegroundWindow()
            uia.ShowWindow(handle, win32con.SW_MINIMIZE)
            yield
        finally:
            uia.ShowWindow(handle, win32con.SW_RESTORE)
