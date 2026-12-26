/**
 * การตั้งค่า URL ของ Backend API (Railway.app)
 * - ตอนรันทดสอบในเครื่อง (localhost / 127.0.0.1) ระบบจะชี้ไปที่ http://127.0.0.1:8000 อัตโนมัติ
 * - เมื่ออยู่บน GitHub Pages จะชี้ไปที่ Railway.app อัตโนมัติ
 */
window.APP_CONFIG = {
  SCHOOL_NAME: "โรงเรียนเทพอุดมวิทยา",
  SYSTEM_TITLE: "ระบบงานกิจการนักเรียน",
  ACADEMIC_YEAR_LABEL: "ปีการศึกษา 2569",
  PRODUCTION_API_URL: "https://studentsaffair-production-216e7b1b.up.railway.app",
  LOCAL_API_URL: "http://127.0.0.1:8000",
  getApiBaseUrl() {
    const override = localStorage.getItem("tuv_api_base_url");
    if (override) return override.replace(/\/+$/, "");
    const host = window.location.hostname;
    if (host === "localhost" || host === "127.0.0.1" || host === "") {
      return this.LOCAL_API_URL;
    }
    return this.PRODUCTION_API_URL.replace(/\/+$/, "");
  },
};
