PYTHON ?= python3
.PHONY: package test
package:
	$(PYTHON) tools/build.py

test: package
	QT_QPA_PLATFORM=offscreen $(PYTHON) tests/test_package.py
