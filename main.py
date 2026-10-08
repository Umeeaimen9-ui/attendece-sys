"""
Smart Attendance System - Attendance Module
Life cycle: Agile (this is one sprint's deliverable)
Style: Object-Oriented Programming
"""
from datetime import date

class Student:
    """Represents a student."""

    def __init__(self, student_id, name):
        self.student_id = student_id
        self.name = name

    def __str__(self):
        return f"{self.student_id} - {self.name}"


class Course:
    """Represents a course with its enrolled students."""

    def __init__(self, course_code, title):
        self.course_code = course_code
        self.title = title
        self.students = {}  # student_id -> Student

    def enroll(self, student):
        self.students[student.student_id] = student

    def __str__(self):
        return f"{self.course_code} - {self.title}"


class AttendanceManager:
    """Marks attendance and produces attendance figures for one course."""

    PRESENT = "Present"
    ABSENT = "Absent"
    MIN_PERCENTAGE = 75  # minimum attendance required

    def __init__(self, course):
        self.course = course
        # records[date][student_id] = "Present" / "Absent"
        self.records = {}

    def mark_attendance(self, student_id, status, on_date=None):
        """Mark one student as Present or Absent for a given date."""
        if student_id not in self.course.students:
            raise ValueError(f"Student {student_id} is not enrolled in {self.course}")
        if status not in (self.PRESENT, self.ABSENT):
            raise ValueError("Status must be 'Present' or 'Absent'")

        on_date = on_date or date.today()
        self.records.setdefault(on_date, {})[student_id] = status

    def mark_class(self, present_ids, on_date=None):
        """Mark a whole class: listed students are Present, everyone else Absent."""
        for student_id in self.course.students:
            status = self.PRESENT if student_id in present_ids else self.ABSENT
            self.mark_attendance(student_id, status, on_date)

    def calculate_attendance(self, student_id):
        """Single reusable place for the percentage calculation (refactored)."""
        total = sum(1 for day in self.records.values() if student_id in day)
        if total == 0:
            return 0.0
        present = sum(
            1 for day in self.records.values()
            if day.get(student_id) == self.PRESENT
        )
        return round(present / total * 100, 2)

    def low_attendance_students(self):
        """Return students below the minimum required percentage."""
        return [
            student for student_id, student in self.course.students.items()
            if self.calculate_attendance(student_id) < self.MIN_PERCENTAGE
        ]

    def print_report(self):
        """Print a simple attendance report for the course."""
        print(f"\nAttendance Report: {self.course}")
        print("-" * 50)
        print(f"{'ID':<10}{'Name':<20}{'Attendance %':<14}{'Status'}")
        for student_id, student in self.course.students.items():
            percent = self.calculate_attendance(student_id)
            status = "OK" if percent >= self.MIN_PERCENTAGE else "SHORT"
            print(f"{student_id:<10}{student.name:<20}{percent:<14}{status}")


def main():
    # Set up a course and enroll students
    course = Course("CS-301", "Software Construction and Development")
    course.enroll(Student("S001", "Ayesha"))
    course.enroll(Student("S002", "Bilal"))
    course.enroll(Student("S003", "Hira"))

    manager = AttendanceManager(course)

    # Three class sessions
    manager.mark_class({"S001", "S002", "S003"}, date(2026, 10, 5))
    manager.mark_class({"S001", "S003"}, date(2026, 10, 6))
    manager.mark_class({"S001"}, date(2026, 10, 7))

    manager.print_report()

    print("\nStudents with low attendance:")
    for student in manager.low_attendance_students():
        print(f"  {student}")


if __name__ == "__main__":
    main()