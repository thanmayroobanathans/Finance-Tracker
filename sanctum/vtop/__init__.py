"""VTOP integration.

There is no official public VTOP API for students. Sanctum therefore never logs in on your behalf and
never sees your password. You authenticate on the real VTOP page yourself (CAPTCHA and all), and one of
three user-controlled capture methods reads the tables you are already allowed to see:

* the companion (``manage.py vtop_connect``): a visible Playwright browser on your own computer;
* the bookmarklet: runs inside your own browser tab on VTOP and hands recognised tables to Sanctum;
* paste or upload: copy a table, or save the page, and import it.

All three feed the same pipeline: tables -> recognised rows -> preview with conflicts -> apply.
"""
