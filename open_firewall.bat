@echo off
REM Run as Administrator (right-click -> Run as administrator). Lets phones/PCs on your network reach the portal.
netsh advfirewall firewall add rule name="MITM Portal 8000" dir=in action=allow protocol=TCP localport=8000 profile=private,domain
echo Done. Port 8000 is now open on private/domain networks.
pause
