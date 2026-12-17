export function AppFooter() {
  return (
    <footer style={{
      width: '100%',
      padding: '12px 40px',
      backgroundColor: 'rgba(201, 223, 246, 0.2)',
      backdropFilter: 'blur(12px)',
      textAlign: 'center',
    }}>
      <p style={{ margin: '0 0 3px', fontSize: 11, color: '#4A6080', lineHeight: 1.6 }}>
        本網頁由中央大學資管系黃姵慈、廖研伃、蔡汶婷、邱韻軒、王淇誼設計開發，胡雅涵、王聖翔教授指導完成。桃園市政府環境保護局「115年桃園市空氣污染物垂直觀測計畫」、中央大學空污與健康種子團隊經費共同支持。
      </p>
      <p style={{ margin: 0, fontSize: 11, color: '#7A9AC0', lineHeight: 1.6 }}>
        資料來源：環境部環境資料開放平臺、中央氣象署開放資料平臺、桃園市環保局、中央大學空品站、環境部空氣品質監測網
      </p>
    </footer>
  );
}
