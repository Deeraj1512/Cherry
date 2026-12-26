import tkinter as tk
import config

class OverlayUI:
    def __init__(self, command_queue, trigger_wake, stop_listening):
        self.command_queue = command_queue
        self.trigger_wake = trigger_wake
        self.stop_listening = stop_listening
        self.root = tk.Tk()
        self.root.title("Cherry")
        self.root.geometry("560x44+{}+48".format((self.root.winfo_screenwidth() - 560) // 2))
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=config.UI_BG, highlightthickness=1, highlightbackground=config.UI_BLUE)
        
        self._build_bar()
        self.toast_window = None
        self.decision_event = None
        self.result_holder = None

    def _build_bar(self):
        # Drag handle
        self.drag_handle = tk.Label(self.root, text="⠿", bg=config.UI_BG, fg=config.UI_CYAN, font=("Segoe UI", 14))
        self.drag_handle.pack(side=tk.LEFT, padx=8)
        
        # Status dot & text
        self.status_dot = tk.Canvas(self.root, width=10, height=10, bg=config.UI_BG, highlightthickness=0)
        self.status_dot.create_oval(2, 2, 8, 8, fill=config.UI_GREEN)
        self.status_dot.pack(side=tk.LEFT, padx=(0, 4))
        
        self.status_text = tk.Label(self.root, text="Ready", bg=config.UI_BG, fg=config.UI_TEXT, font=("Segoe UI", 10))
        self.status_text.pack(side=tk.LEFT)
        
        # Text input
        self.entry = tk.Entry(self.root, bg=config.UI_SURFACE, fg=config.UI_TEXT, insertbackground=config.UI_CYAN,
                              relief=tk.FLAT, font=("Segoe UI", 10), width=30)
        self.entry.pack(side=tk.LEFT, padx=10)
        self.entry.bind("<Return>", lambda e: self._submit_text())
        
        # Talk button
        self.talk_btn = tk.Label(self.root, text="🎤", bg=config.UI_BG, fg=config.UI_TEXT, font=("Segoe UI", 14), cursor="hand2")
        self.talk_btn.pack(side=tk.RIGHT, padx=8)
        self.talk_btn.bind("<Button-1>", lambda e: self.trigger_wake())
        
        # Stop button
        self.stop_btn = tk.Label(self.root, text="⏹", bg=config.UI_BG, fg=config.UI_AMBER, font=("Segoe UI", 14), cursor="hand2")
        self.stop_btn.pack(side=tk.RIGHT, padx=8)
        self.stop_btn.bind("<Button-1>", lambda e: self.stop_listening())

        # Dragging logic
        self.drag_handle.bind("<ButtonPress-1>", self._start_drag)
        self.drag_handle.bind("<B1-Motion>", self._do_drag)
        self.status_text.bind("<ButtonPress-1>", self._start_drag)
        self.status_text.bind("<B1-Motion>", self._do_drag)

    def _start_drag(self, event):
        self._drag_x = event.x
        self._drag_y = event.y

    def _do_drag(self, event):
        x = self.root.winfo_x() + event.x - self._drag_x
        y = self.root.winfo_y() + event.y - self._drag_y
        self.root.geometry(f"+{x}+{y}")

    def _submit_text(self):
        text = self.entry.get().strip()
        if text:
            self.command_queue.put(text)
            self.entry.delete(0, tk.END)

    def set_status(self, text, color=config.UI_GREEN):
        self.status_text.config(text=text)
        self.status_dot.delete("all")
        self.status_dot.create_oval(2, 2, 8, 8, fill=color)

    def show_confirmation_toast(self, message, decision_event, result_holder):
        if self.toast_window:
            self.toast_window.destroy()
            
        self.decision_event = decision_event
        self.result_holder = result_holder
        
        self.toast_window = tk.Toplevel(self.root)
        self.toast_window.overrideredirect(True)
        self.toast_window.attributes("-topmost", True)
        self.toast_window.configure(bg=config.UI_SURFACE, highlightthickness=1, highlightbackground=config.UI_BLUE)
        
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.toast_window.geometry(f"340x115+{sw-360}+{sh-160}")
        
        tk.Label(self.toast_window, text=message, bg=config.UI_SURFACE, fg=config.UI_TEXT, 
                 font=("Segoe UI", 10), wraplength=300, justify="left").pack(pady=10)
        
        btn_frame = tk.Frame(self.toast_window, bg=config.UI_SURFACE)
        btn_frame.pack(fill=tk.X, padx=10)
        
        tk.Button(btn_frame, text="✓ Yes, Proceed", bg=config.UI_GREEN, fg="white", relief=tk.FLAT, 
                  font=("Segoe UI", 9, "bold"), command=self._toast_yes).pack(side=tk.LEFT, padx=5, fill=tk.X, expand=True)
        tk.Button(btn_frame, text="✕ Cancel", bg=config.UI_AMBER, fg="white", relief=tk.FLAT, 
                  font=("Segoe UI", 9, "bold"), command=self._toast_no).pack(side=tk.LEFT, padx=5, fill=tk.X, expand=True)
                  
        self.toast_window.bind("<Return>", lambda e: self._toast_yes())
        self.toast_window.bind("<Escape>", lambda e: self._toast_no())

    def _toast_yes(self):
        if self.result_holder is not None:
            self.result_holder['result'] = True
        if self.decision_event:
            self.decision_event.set()
        self._destroy_toast()

    def _toast_no(self):
        if self.result_holder is not None:
            self.result_holder['result'] = False
        if self.decision_event:
            self.decision_event.set()
        self._destroy_toast()

    def _destroy_toast(self):
        if self.toast_window:
            self.toast_window.destroy()
            self.toast_window = None

    def build_and_run(self):
        self.root.mainloop()