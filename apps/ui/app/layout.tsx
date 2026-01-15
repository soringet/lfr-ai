export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en"><body style={{fontFamily:"ui-sans-serif"}}>{children}</body></html>
  );
}
