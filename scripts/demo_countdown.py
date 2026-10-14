import sys
from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
from PyObjCTools import AppHelper
from agentic_os.ui.countdown import show_countdown
app = NSApplication.sharedApplication()
app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
def done(c):
    print("RESULT cancelled=%s" % c, flush=True)
    AppHelper.stopEventLoop()
show_countdown("Kai: office morning (DRY RUN, launches nothing)", "Opens Antigravity IDE and runs /good-morning. Press Cancel to stop it.", int(sys.argv[1]), done)
AppHelper.runEventLoop()
