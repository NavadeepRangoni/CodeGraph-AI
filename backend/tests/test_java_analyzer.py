from app.analysis.java_analyzer import analyze_java

CONTROLLER = """\
package demo;

import java.sql.DriverManager;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestTemplate;

@RestController
@RequestMapping("/api")
public class Users extends Base implements Auditable {
    private RestTemplate rest;

    @GetMapping({"/users", "/people"})
    public void list() {
        this.rest.getForObject("http://svc/items", String.class);
    }

    @RequestMapping(value = "/save", method = RequestMethod.POST)
    void save() throws Exception {
        DriverManager.getConnection("jdbc:x", "u", "p");
        new Helper().run();
    }
}
"""


def test_java_facts() -> None:
    result = analyze_java("Users.java", CONTROLLER)

    assert result.status == "ok"
    assert result.symbols[0].bases == ["Base"]
    assert result.symbols[0].implements == ["Auditable"]
    assert [s.qualified_name for s in result.symbols] == ["Users", "Users.list", "Users.save"]
    assert [(r.method, r.path, r.handler) for r in result.routes] == [
        ("GET", "/api/users", "Users.list"), ("GET", "/api/people", "Users.list"),
        ("POST", "/api/save", "Users.save"),
    ]
    assert result.requests[0].url == "http://svc/items"
    assert [(s.kind, s.line) for s in result.signals] == [("database", 19)]
    assert [e.name for e in result.exports] == ["Users"]
    assert ("Helper", "new") in {(c.callee, c.kind) for c in result.calls}


def test_annotations_without_spring_are_ignored() -> None:
    result = analyze_java("A.java", 'class A { @GetMapping("/x") void f() {} }')

    assert result.routes == []


def test_spring_data_repository() -> None:
    result = analyze_java(
        "R.java",
        "import org.springframework.data.jpa.repository.JpaRepository;\n"
        "interface R extends JpaRepository<User, Long> {}\n",
    )

    assert result.signals[0].kind == "database"


def test_malformed_java() -> None:
    result = analyze_java("A.java", "class A { void f( { }")

    assert result.status == "partial"
