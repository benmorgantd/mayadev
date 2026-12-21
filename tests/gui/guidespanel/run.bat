@echo off

:: The Asset Editor's Guides tab docked in a GUI Maya. Manual: it opens Maya. Needs RIGMODULES_PLUGIN (a RigModules.mll that has
:: setRigGuidePlacement) and RIGMODULES_PYTHON (RigModules' python folder).
python "%~dp0run.py"
