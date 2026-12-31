"""Opens a plain red window with the given title. Run by the red_window fixture."""

import sys
import tkinter as tk

root = tk.Tk()
root.geometry("400x300+100+100")
root.configure(bg="red")
# The tests find the window by its title, so only set it once Windows has drawn the
# window. Until then (up to 70 ms) PrintWindow can return a black picture.
root.after(300, lambda: root.title(sys.argv[1]))
# In case pytest gets killed before it can close the window
root.after(30_000, root.destroy)
root.mainloop()
