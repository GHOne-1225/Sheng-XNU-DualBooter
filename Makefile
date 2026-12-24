# SPDX-License-Identifier: BSD-2-Clause-Patent
.PHONY: all selector assets test pack verify preview check clean

all: selector

selector:
	$(MAKE) -C firmware/selector all

assets:
	python3 tools/gen_assets.py

test:
	$(MAKE) -C firmware/selector test
	python3 -m unittest discover -s tests -v

pack: selector
	python3 tools/pack_dual_boot.py pack

verify:
	python3 tools/pack_dual_boot.py verify out/boot-dualboot-12gb.img

preview:
	python3 tools/preview.py

check: test pack verify

clean:
	$(MAKE) -C firmware/selector clean
	rm -rf out tests/__pycache__ tools/__pycache__
