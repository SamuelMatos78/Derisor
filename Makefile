CC ?= cc
PYTHON ?= python3
CPPFLAGS += -I.
CFLAGS ?= -std=c11 -Wall -Wextra -Wpedantic -Werror -O2
LDLIBS = -lm
CORE = decision.c blind.c uncertainty.c poker.c util.c
C_TESTS = tests/c/test.c tests/c/poker_checks.c tests/c/extensions_checks.c
API_CHECKS = tests/c/api_checks.c
SOURCES = $(C_TESTS) $(CORE)
HEADERS = policy.h decision.h uncertainty.h poker.h elements.h util.h

.PHONY: all check check-python check-pair check-bridge check-all sanitize clean buyer-graph graph-editor
all: .build/test .build/api-checks .build/libderrisor.so .build/libbuyergraph.so

buyer-graph:
	$(PYTHON) -m Buyer.build_graph

graph-editor: .build/libderrisor.so .build/libbuyergraph.so
	$(PYTHON) human_data/buyer/graph_editor_server.py

human_data/buyer/generated/rounds.h: Buyer/build_graph.py Buyer/graph.py Buyer/connections.py Buyer/context_graph.py Buyer/response.py Buyer/purchase.py Buyer/priorities.py Buyer/policies.py Buyer/strategy.py policy.h Buyer/model.py Buyer/evaluate.py Buyer/market.py blind.c decision.c decision.h derrisor_api.c human_data/buyer/connection_rules.json human_data/buyer/market.json Buyer/native/math_graph.c human_data/buyer/rules.json human_data/buyer/synergies.json human_data/jokers/jokers.json human_data/consumables/consumables.json human_data/vouchers/vouchers.json
	$(PYTHON) -m Buyer.build_graph

.build/libbuyergraph.so: Buyer/native/math_graph.c human_data/buyer/generated/rounds.h Makefile
	mkdir -p .build
	$(CC) $(CPPFLAGS) $(CFLAGS) -fPIC -shared Buyer/native/math_graph.c $(LDLIBS) -o $@.tmp
	mv -f $@.tmp $@

.build/test: $(SOURCES) $(HEADERS)
	mkdir -p .build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(SOURCES) $(LDLIBS) -o $@

.build/libderrisor.so: derrisor_api.c derrisor_api.h $(CORE) $(HEADERS) Makefile
	mkdir -p .build
	$(CC) $(CPPFLAGS) $(CFLAGS) -fPIC -shared derrisor_api.c $(CORE) $(LDLIBS) -o $@.tmp
	mv -f $@.tmp $@

.build/api-checks: $(API_CHECKS) derrisor_api.c derrisor_api.h $(CORE) $(HEADERS)
	mkdir -p .build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(API_CHECKS) derrisor_api.c $(CORE) $(LDLIBS) -o $@

check: .build/test .build/api-checks .build/graph-checks .build/leaf-checks
	./.build/test
	./.build/api-checks
	./.build/graph-checks
	./.build/leaf-checks

.build/leaf-checks: tests/c/leaf_checks.c $(CORE) $(HEADERS)
	mkdir -p .build
	$(CC) $(CPPFLAGS) $(CFLAGS) tests/c/leaf_checks.c $(CORE) $(LDLIBS) -o $@

.build/graph-checks: tests/c/graph_checks.c Buyer/native/math_graph.c human_data/buyer/generated/rounds.h
	mkdir -p .build
	$(CC) $(CPPFLAGS) $(CFLAGS) tests/c/graph_checks.c Buyer/native/math_graph.c $(LDLIBS) -o $@.tmp
	mv -f $@.tmp $@

check-python: all
	$(PYTHON) -m unittest -v tests.test_graph_base_value tests.test_native_bridge tests.test_planet_discard tests.test_buyer_architecture tests.test_refactor tests.test_python tests.test_math_audit tests.test_eye tests.test_buyer tests.test_shopping tests.test_quality tests.test_hidden tests.test_pricing tests.test_market tests.test_seed_benchmark tests.test_connections tests.test_skips tests.test_batch_response tests.test_order_graph tests.test_window_leaf tests.test_series03 tests.test_context_graph tests.test_series05 tests.test_buyer_fast_equivalence

# Visual integration is separate so the C/FFI baseline needs no OpenCV/Tesseract.
check-bridge: all
	DERRISOR_ROOT="$(CURDIR)" DERISOR_BRIDGE_PROJECT="$(CURDIR)/bridge" $(PYTHON) -m unittest discover -s bridge/tests -v

check-pair: all check-bridge
	$(PYTHON) -m unittest -v tests.test_balatrobot tests.test_derisor_bridge tests.test_pairplay view.tests.test_reader view.tests.test_live_digits view.tests.test_consumables view.tests.test_tooltips

check-all: check check-python check-bridge

sanitize: all $(API_CHECKS) $(SOURCES) $(HEADERS) derrisor_api.c derrisor_api.h
	mkdir -p .build
	$(CC) $(CPPFLAGS) -std=c11 -Wall -Wextra -Wpedantic -Werror -g -O1 -fsanitize=address,undefined -fno-omit-frame-pointer $(SOURCES) $(LDLIBS) -o .build/test-sanitize
	ASAN_OPTIONS=detect_leaks=0 ./.build/test-sanitize
	$(CC) $(CPPFLAGS) -std=c11 -Wall -Wextra -Wpedantic -Werror -g -O1 -fsanitize=address,undefined -fno-omit-frame-pointer $(API_CHECKS) derrisor_api.c $(CORE) $(LDLIBS) -o .build/api-sanitize
	ASAN_OPTIONS=detect_leaks=0 ./.build/api-sanitize
	$(CC) $(CPPFLAGS) -std=c11 -Wall -Wextra -Wpedantic -Werror -g -O1 -fsanitize=address,undefined -fno-omit-frame-pointer tests/c/graph_checks.c Buyer/native/math_graph.c $(LDLIBS) -o .build/graph-sanitize
	ASAN_OPTIONS=detect_leaks=0 ./.build/graph-sanitize
	$(CC) $(CPPFLAGS) -std=c11 -Wall -Wextra -Wpedantic -Werror -g -O1 -fsanitize=address,undefined -fno-omit-frame-pointer tests/c/leaf_checks.c $(CORE) $(LDLIBS) -o .build/leaf-sanitize
	ASAN_OPTIONS=detect_leaks=0 ./.build/leaf-sanitize
	$(CC) $(CPPFLAGS) -std=c11 -Wall -Wextra -Wpedantic -Werror -g -O1 -fsanitize=undefined -fno-sanitize-recover=all -fPIC -shared derrisor_api.c $(CORE) $(LDLIBS) -o .build/libderrisor-ubsan.so
	DERRISOR_LIBRARY="$(CURDIR)/.build/libderrisor-ubsan.so" $(PYTHON) -m unittest -v tests.test_graph_base_value tests.test_native_bridge tests.test_planet_discard tests.test_buyer_architecture tests.test_refactor tests.test_python tests.test_math_audit tests.test_eye tests.test_buyer tests.test_shopping tests.test_quality tests.test_hidden tests.test_pricing tests.test_market tests.test_seed_benchmark tests.test_connections tests.test_skips tests.test_batch_response tests.test_order_graph tests.test_window_leaf tests.test_series03 tests.test_context_graph

clean:
	rm -rf .build
