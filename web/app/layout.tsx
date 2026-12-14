import "@fontsource-variable/manrope/index.css";
import "./style.css";
export const metadata = {
  title: "Turno · Agenda de citas",
  description: "Elige tu servicio y reserva un horario.",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    // Extensiones como LanguageTool añaden atributos a <html> antes de la hidratación.
    <html lang="es" suppressHydrationWarning>
      <body>
        {children}
        <footer className="wrap icon-credits">
          Iconos de{" "}
          <a href="https://www.flaticon.es/autores/omoonstd">O.moonstd</a> en{" "}
          <a href="https://www.flaticon.es/">Flaticon</a>
        </footer>
      </body>
    </html>
  );
}
