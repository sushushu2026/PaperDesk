using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Xml.Linq;

namespace RevisionDesk {
public static class DomesticTranslation {
 static readonly object BaiduGate=new object();
 static DateTime baiduNext=DateTime.MinValue;
 public static string StoreSecret(string secret){
  return String.IsNullOrEmpty(secret)?"":Convert.ToBase64String(ProtectedData.Protect(Encoding.UTF8.GetBytes(secret),null,DataProtectionScope.CurrentUser));
 }
 public static string ReadSecret(XElement config,string provider){
  string value=(string)config.Attribute(provider+"Secret");
  if(String.IsNullOrEmpty(value))return "";
  try{return Encoding.UTF8.GetString(ProtectedData.Unprotect(Convert.FromBase64String(value),null,DataProtectionScope.CurrentUser));}
  catch(CryptographicException){return "";}
  catch(FormatException){return "";}
 }
 static string Digest(HashAlgorithm algorithm,string input){
  using(algorithm)return BitConverter.ToString(algorithm.ComputeHash(Encoding.UTF8.GetBytes(input))).Replace("-","").ToLowerInvariant();
 }
 public static Dictionary<string,string> Fields(bool baidu,string id,string key,string text,string from,string to,string salt,string timestamp){
  var result=new Dictionary<string,string>{
   {"q",text},{"from",from=="zh-CN"?(baidu?"zh":"zh-CHS"):from},
   {"to",to=="zh-CN"?(baidu?"zh":"zh-CHS"):to},{"salt",salt}
  };
  if(baidu){result["appid"]=id;result["sign"]=Digest(MD5.Create(),id+text+salt+key);}
  else{
   string input=text.Length<=20?text:text.Substring(0,10)+text.Length.ToString(CultureInfo.InvariantCulture)+text.Substring(text.Length-10);
   result["appKey"]=id;result["curtime"]=timestamp;result["signType"]="v3";result["sign"]=Digest(SHA256.Create(),id+input+salt+timestamp+key);
  }
  return result;
 }
 public static bool Configured(XElement config,string provider){
  string owner=TranslationQuota.CredentialsProvider(provider);
  return (TranslationQuota.KeyOnly(provider)||!String.IsNullOrWhiteSpace((string)config.Attribute(owner+"Id")))
   && ReadSecret(config,owner).Length>0;
 }
 internal static string PostText(string url,byte[] payload,string contentType,string apiKey=null){
  var request=(HttpWebRequest)WebRequest.Create(url);request.Method="POST";request.ContentType=contentType;
  request.Timeout=60000;request.ReadWriteTimeout=60000;request.AllowAutoRedirect=false;
  if(!String.IsNullOrEmpty(apiKey))request.Headers[HttpRequestHeader.Authorization]="Bearer "+apiKey;
  request.ContentLength=payload.Length;
  using(var body=request.GetRequestStream())body.Write(payload,0,payload.Length);
  try {
   using(var response=request.GetResponse())using(var stream=new StreamReader(response.GetResponseStream(),Encoding.UTF8))
    return stream.ReadToEnd();
  }catch(WebException error){
   var response=error.Response as HttpWebResponse;
   if(response==null)throw;
   using(response)throw new IOException("翻译服务返回 HTTP "+(int)response.StatusCode+"。请核对 API Key、地域及服务权限。");
  }
 }
 internal static byte[] Form(Dictionary<string,string> values){
  return Encoding.UTF8.GetBytes(String.Join("&",values.Select(pair=>pair.Key+"="+WebUtility.UrlEncode(pair.Value))));
 }
 static Dictionary<string,object> Post(string url,Dictionary<string,string> values,string apiKey=null){
  return new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(
   PostText(url,Form(values),"application/x-www-form-urlencoded; charset=UTF-8",apiKey));
 }
 public static string Result(bool baidu,Dictionary<string,object> response){
  object error,lines;
  if(response.TryGetValue(baidu?"error_code":"errorCode",out error)&&Convert.ToString(error)!="0")
   throw new IOException((baidu?"百度":"有道")+"翻译返回错误 "+Convert.ToString(error)+"。请检查凭据、额度或服务设置。");
  if(!response.TryGetValue(baidu?"trans_result":"translation",out lines)||!(lines is IList))
   throw new IOException("翻译服务未返回译文。");
  var translations=((IList)lines).Cast<object>().Select(item=>{
   var part=item as Dictionary<string,object>;object text;
   return baidu?(part!=null&&part.TryGetValue("dst",out text)?Convert.ToString(text):""):Convert.ToString(item);
  }).Where(line=>!String.IsNullOrWhiteSpace(line)).ToList();
  if(translations.Count==0)throw new IOException("翻译服务返回了空译文。");
  return String.Join("\n",translations);
 }
 public static string Translate(XElement config,string provider,string text,string from,string to){
  bool bearer=provider=="baiduLlmApi";
  bool llm=provider=="baiduLlm"||bearer;
  bool baidu=provider=="baidu"||llm;
  string owner=TranslationQuota.CredentialsProvider(provider);
  string id=(string)config.Attribute(owner+"Id"),key=ReadSecret(config,owner);
  if(bearer&&String.IsNullOrWhiteSpace(key))throw new IOException("请填写百度翻译开放平台的 API Key。");
  if(!bearer&&(String.IsNullOrWhiteSpace(id)||String.IsNullOrWhiteSpace(key)))throw new IOException("请在设置中填写"+(baidu?"百度 APP ID 和密钥。":"有道应用 ID 和密钥。"));
  var translations=new List<string>();
  var chunks=Files.EnglishChunks(text,llm?4800:(baidu?950:3500)).Where(chunk=>!String.IsNullOrWhiteSpace(chunk)).ToList();
  TranslationQuota.Check(config,provider,chunks.Sum(chunk=>TranslationQuota.Characters(chunk)));
  foreach(string chunk in chunks){
   string timestamp=((long)(DateTime.UtcNow-new DateTime(1970,1,1)).TotalSeconds).ToString(CultureInfo.InvariantCulture);
   var values=bearer?new Dictionary<string,string>{{"q",chunk},{"from",from=="zh-CN"?"zh":from},{"to",to=="zh-CN"?"zh":to}}:
    Fields(baidu,id,key,chunk,from,to,Guid.NewGuid().ToString("N"),timestamp);
   Dictionary<string,object> result;
   DateTimeOffset sent=DateTimeOffset.UtcNow;
   if(baidu)lock(BaiduGate){
    var wait=baiduNext-DateTime.UtcNow;if(wait>TimeSpan.Zero)Thread.Sleep(wait);
    sent=DateTimeOffset.UtcNow;
    TranslationQuota.Send(config,provider,TranslationQuota.Characters(chunk),sent);
    baiduNext=DateTime.UtcNow.AddMilliseconds(1050);
    if(llm){
     values["model_type"]="llm";
     string appId=(string)config.Attribute("baiduId");
     if(bearer&&!String.IsNullOrWhiteSpace(appId))values["appid"]=appId;
     var json=new JavaScriptSerializer();
     result=json.Deserialize<Dictionary<string,object>>(PostText("https://fanyi-api.baidu.com/ait/api/aiTextTranslate",
      Encoding.UTF8.GetBytes(json.Serialize(values)),"application/json",bearer?key:null));
    }else result=Post("https://fanyi-api.baidu.com/api/trans/vip/translate",values);
   }else{
    TranslationQuota.Send(config,provider,TranslationQuota.Characters(chunk),DateTimeOffset.UtcNow);
    result=Post("https://openapi.youdao.com/api",values);
   }
   object code;
   if(llm&&result.TryGetValue("error_code",out code)&&Convert.ToString(code)!="0"){
    TranslationQuota.Release(config,provider,TranslationQuota.Characters(chunk),sent);
    if(Convert.ToString(code)=="53001")
     throw new IOException("百度大模型拒绝请求（53001）。请确认控制台已开通大模型文本翻译；APP ID 方式仍失败时，可切换到「百度大模型 · API Key」。");
   }
   translations.Add(Result(baidu,result));
  }
  return String.Join("\n",translations);
 }
}
}
