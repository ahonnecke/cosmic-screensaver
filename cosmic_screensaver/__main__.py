import atexit
import ctypes
import dataclasses
import os
import pathlib
import signal
import struct
import sys
import time

import glfw
from OpenGL import GL as gl


VERTEX_SHADER_SRC = """\
#version 330 core
in vec2 in_pos;
void main() { gl_Position = vec4(in_pos, 0.0, 1.0); }
"""


FRAGMENT_WRAPPER = """\
#version 330 core
uniform vec3 iResolution;
uniform float iTime;
out vec4 fragColor;

{shader_body}

void main() {{
    vec4 c = vec4(0.0);
    mainImage(c, gl_FragCoord.xy);
    fragColor = c;
}}
"""


PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_SHADER = PROJECT_ROOT / "shaders" / "dark_transit.frag"
TARGET_FPS = 60.0
MOUSE_DISMISS_PIXELS = 8.0
INPUT_GRACE_SECONDS = 0.7


@dataclasses.dataclass
class MonitorRenderer:
    name: str
    width: int
    height: int
    window: object
    program: int
    vao: int
    loc_iresolution: int
    loc_itime: int


def log(msg: str) -> None:
    if os.environ.get("COSMIC_SCREENSAVER_DEBUG"):
        print(f"[screensaver] {msg}", file=sys.stderr, flush=True)


def pid_file_path() -> pathlib.Path:
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return pathlib.Path(runtime_dir) / "cosmic-screensaver.pid"


def write_pid_file():
    path = pid_file_path()
    path.write_text(str(os.getpid()), encoding="utf-8")
    atexit.register(lambda: path.unlink(missing_ok=True))


def load_shader_body(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")


def set_window_hints():
    glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 3)
    glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
    glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)
    glfw.window_hint(glfw.OPENGL_FORWARD_COMPAT, glfw.TRUE)
    glfw.window_hint(glfw.DECORATED, glfw.FALSE)
    glfw.window_hint(glfw.FOCUSED, glfw.TRUE)
    glfw.window_hint(glfw.FOCUS_ON_SHOW, glfw.TRUE)
    glfw.window_hint(glfw.FLOATING, glfw.TRUE)


def compile_shader(src: str, kind: int) -> int:
    shader = gl.glCreateShader(kind)
    gl.glShaderSource(shader, src)
    gl.glCompileShader(shader)
    if not gl.glGetShaderiv(shader, gl.GL_COMPILE_STATUS):
        info = gl.glGetShaderInfoLog(shader).decode("utf-8", "replace")
        raise RuntimeError(f"shader compile failed:\n{info}")
    return shader


def link_program(vert_src: str, frag_src: str) -> int:
    vert = compile_shader(vert_src, gl.GL_VERTEX_SHADER)
    frag = compile_shader(frag_src, gl.GL_FRAGMENT_SHADER)
    prog = gl.glCreateProgram()
    gl.glAttachShader(prog, vert)
    gl.glAttachShader(prog, frag)
    gl.glBindAttribLocation(prog, 0, b"in_pos")
    gl.glLinkProgram(prog)
    if not gl.glGetProgramiv(prog, gl.GL_LINK_STATUS):
        info = gl.glGetProgramInfoLog(prog).decode("utf-8", "replace")
        raise RuntimeError(f"shader link failed:\n{info}")
    gl.glDeleteShader(vert)
    gl.glDeleteShader(frag)
    return prog


def make_fullscreen_quad_vao() -> int:
    vao = gl.glGenVertexArrays(1)
    gl.glBindVertexArray(vao)
    vbo = gl.glGenBuffers(1)
    gl.glBindBuffer(gl.GL_ARRAY_BUFFER, vbo)
    quad = struct.pack("8f", -1.0, -1.0, 1.0, -1.0, -1.0, 1.0, 1.0, 1.0)
    gl.glBufferData(gl.GL_ARRAY_BUFFER, len(quad), quad, gl.GL_STATIC_DRAW)
    gl.glVertexAttribPointer(0, 2, gl.GL_FLOAT, gl.GL_FALSE, 0, ctypes.c_void_p(0))
    gl.glEnableVertexAttribArray(0)
    gl.glBindVertexArray(0)
    return vao


def create_window_for_monitor(monitor, shader_body: str) -> MonitorRenderer:
    name = glfw.get_monitor_name(monitor).decode("utf-8", "replace")
    mode = glfw.get_video_mode(monitor)
    width, height = mode.size.width, mode.size.height

    set_window_hints()
    window = glfw.create_window(width, height, f"cosmic-screensaver:{name}", monitor, None)
    if not window:
        raise RuntimeError(f"glfw create_window failed for monitor {name!r}")

    glfw.make_context_current(window)
    glfw.swap_interval(0)
    glfw.set_input_mode(window, glfw.CURSOR, glfw.CURSOR_HIDDEN)

    frag_src = FRAGMENT_WRAPPER.format(shader_body=shader_body)
    program = link_program(VERTEX_SHADER_SRC, frag_src)
    vao = make_fullscreen_quad_vao()
    loc_iresolution = gl.glGetUniformLocation(program, b"iResolution")
    loc_itime = gl.glGetUniformLocation(program, b"iTime")

    fb_width, fb_height = glfw.get_framebuffer_size(window)
    log(f"monitor {name!r}: {width}x{height} fb={fb_width}x{fb_height} prog={program} vao={vao}")
    return MonitorRenderer(
        name=name, width=fb_width, height=fb_height,
        window=window, program=program, vao=vao,
        loc_iresolution=loc_iresolution, loc_itime=loc_itime,
    )


def install_dismiss_handlers(window, state):
    def request_dismiss():
        if time.monotonic() - state["start"] < INPUT_GRACE_SECONDS:
            return
        state["dismissed"] = True

    def on_key(_w, key, _scancode, action, _mods):
        log(f"key key={key} action={action}")
        if action == glfw.PRESS:
            request_dismiss()

    def on_button(_w, button, action, _mods):
        log(f"button button={button} action={action}")
        if action == glfw.PRESS:
            request_dismiss()

    def on_cursor(w, x, y):
        key = id(w)
        anchor = state["cursor_anchors"].get(key)
        if anchor is None:
            state["cursor_anchors"][key] = (x, y)
            return
        ix, iy = anchor
        if (x - ix) ** 2 + (y - iy) ** 2 > MOUSE_DISMISS_PIXELS ** 2:
            log("cursor moved — dismissing")
            request_dismiss()

    glfw.set_key_callback(window, on_key)
    glfw.set_mouse_button_callback(window, on_button)
    glfw.set_cursor_pos_callback(window, on_cursor)


def main():
    shader_path = pathlib.Path(os.environ.get("COSMIC_SCREENSAVER_SHADER", DEFAULT_SHADER))
    if not shader_path.is_file():
        sys.exit(f"shader file not found: {shader_path}")

    write_pid_file()

    if not glfw.init():
        sys.exit("glfw init failed")

    state = {"dismissed": False, "start": time.monotonic(), "cursor_anchors": {}}

    def on_signal(_signum, _frame):
        state["dismissed"] = True
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGHUP, on_signal)

    renderers: list[MonitorRenderer] = []
    try:
        shader_body = load_shader_body(shader_path)
        monitors = glfw.get_monitors()
        log(f"found {len(monitors)} monitors")
        for m in monitors:
            renderers.append(create_window_for_monitor(m, shader_body))

        if not renderers:
            sys.exit("no monitors detected")

        for r in renderers:
            install_dismiss_handlers(r.window, state)

        frame_budget = 1.0 / TARGET_FPS
        while not state["dismissed"]:
            if any(glfw.window_should_close(r.window) for r in renderers):
                break
            frame_start = time.monotonic()
            t = float(frame_start - state["start"])
            for r in renderers:
                glfw.make_context_current(r.window)
                gl.glViewport(0, 0, r.width, r.height)
                gl.glClearColor(0.0, 0.0, 0.0, 1.0)
                gl.glClear(gl.GL_COLOR_BUFFER_BIT)
                gl.glUseProgram(r.program)
                gl.glUniform3f(r.loc_iresolution, float(r.width), float(r.height), 0.0)
                gl.glUniform1f(r.loc_itime, t)
                gl.glBindVertexArray(r.vao)
                gl.glDrawArrays(gl.GL_TRIANGLE_STRIP, 0, 4)
                glfw.swap_buffers(r.window)
            glfw.poll_events()
            elapsed = time.monotonic() - frame_start
            if elapsed < frame_budget:
                time.sleep(frame_budget - elapsed)
    finally:
        glfw.terminate()


if __name__ == "__main__":
    main()
